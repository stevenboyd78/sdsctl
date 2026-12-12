"""Synthetic acceptance for the read-only paired-transfer command."""

from __future__ import annotations

import hashlib
import os
from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest

from sds200 import cli, favorites_profile_store, favorites_usb_transfer, favorites_write_usb
from sds200.favorites_profile_store import FavoritesProfileCompatibility, FavoritesProfileStore
from sds200.favorites_storage import FavoritesStorageDocument, FavoritesStorageSnapshot
from sds200.favorites_storage_evidence import favorites_tree_evidence
from sds200.favorites_usb_transfer import (
    MAX_FAVORITES_USB_TRANSFER_BYTES,
    build_favorites_usb_transfer,
)
from tests.test_favorites_write_usb import _usb_write_fixture

_FIXTURES = Path(__file__).parent / "fixtures" / "favorites"
_PROFILE_ID = "synthetic-profile-revision-01"
_HPD = "f_000001.hpd"
_SDS100 = FavoritesProfileCompatibility.SDS100


@pytest.fixture
def transfer_files(tmp_path: Path) -> tuple[Path, Path]:
    if not all(getattr(os, flag, 0) for flag in ("O_NOFOLLOW", "O_NONBLOCK")):
        pytest.skip("the copied-transfer preview requires no-follow and non-blocking reads")
    copied = tmp_path / "favorites_lists"
    copied.mkdir()
    catalog = (_FIXTURES / "synthetic-f_list.cfg").read_bytes()
    before = (_FIXTURES / "synthetic-favorites.hpd").read_bytes()
    after = before.replace(b"Synthetic Channel", b"Copied Dispatch", 1)
    (copied / "f_list.cfg").write_bytes(catalog)
    (copied / _HPD).write_bytes(before)

    baseline = FavoritesStorageSnapshot(catalog, (FavoritesStorageDocument(_HPD, before),))
    intended = replace(baseline, documents=(FavoritesStorageDocument(_HPD, after),))
    with FavoritesProfileStore(tmp_path / "profiles", token_factory=lambda: _PROFILE_ID) as store:
        older = store.create_profile("Synthetic Profile", _SDS100, baseline)
        newer = store.save_revision(_PROFILE_ID, expected_revision=1, snapshot=intended)
        archive = tmp_path / "transfer.zip"
        archive.write_bytes(build_favorites_usb_transfer(older, newer))
    return archive, copied


def _preview_args(archive: Path, copied: Path) -> list[str]:
    return [
        "favorites",
        "preview-transfer",
        "--archive",
        str(archive),
        "--copied-tree",
        str(copied),
    ]


def test_transfer_preview_parser_requires_archive_and_copy(tmp_path: Path) -> None:
    parser = cli.build_parser()
    for options in (
        ["--archive", str(tmp_path / "transfer.zip")],
        ["--copied-tree", str(tmp_path)],
        [*_preview_args(tmp_path / "transfer.zip", tmp_path)[2:], "--usb", str(tmp_path)],
    ):
        with pytest.raises(SystemExit):
            parser.parse_args(["favorites", "preview-transfer", *options])


@pytest.mark.parametrize("stale", [False, True])
def test_transfer_preview_matches_explicit_mounted_usb(
    transfer_files: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stale: bool,
) -> None:
    archive, copied = transfer_files
    mountinfo, block, mount, favorites = _usb_write_fixture(
        tmp_path / "mounted", catalog=(copied / "f_list.cfg").read_bytes(),
    )
    channel = (copied / _HPD).read_bytes()
    if stale:
        channel = channel.replace(b"155000000", b"155001000", 1)
    (favorites / _HPD).write_bytes(channel)
    (favorites / "unmanaged.txt").write_bytes(b"Preserve this note.\n")
    before = favorites_tree_evidence(favorites)

    def unexpected_write(*args: object, **kwargs: object) -> None:
        pytest.fail("USB transfer preview must never invoke the executor")

    monkeypatch.setattr(favorites_write_usb, "execute_favorites_usb_write", unexpected_write)
    monkeypatch.setattr(
        favorites_usb_transfer, "review_favorites_usb_transfer",
        partial(
            favorites_usb_transfer.review_favorites_usb_transfer,
            mountinfo_path=mountinfo, sys_dev_block_directory=block,
        ),
    )

    result = cli.main([
        "favorites", "preview-transfer", "--archive", str(archive), "--usb", str(mount),
    ])
    captured = capsys.readouterr()
    assert favorites_tree_evidence(favorites) == before
    if stale:
        assert result == 2
        assert captured.out == ""
        assert "does not exactly match the write-plan baseline" in captured.err
    else:
        assert result == 0
        assert not captured.err
        assert f"USB Favorites directory {str(favorites)!r}" in captured.out
        assert f"Mounted Favorites tree SHA-256 {before.sha256}" in captured.out
        assert "Before  'Synthetic Channel'" in captured.out
        assert "After   'Copied Dispatch'" in captured.out


def test_transfer_preview_validates_archive_before_reading_mounted_usb(
    transfer_files: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    archive, _ = transfer_files
    archive.write_bytes(b"This is invalid transfer archive data.\n")

    def unexpected_preflight(*args: object, **kwargs: object) -> None:
        pytest.fail("A malformed transfer reached the mounted target")

    monkeypatch.setattr(favorites_write_usb, "preflight_favorites_usb_write", unexpected_preflight)
    assert cli.main([
        "favorites", "preview-transfer", "--archive", str(archive),
        "--usb", str(tmp_path / "missing"),
    ]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "ZIP directory" in captured.err


def test_transfer_preview_reports_exact_rename_without_modifying_its_inputs(
    transfer_files: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    archive, copied = transfer_files
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    original = {path: path.read_bytes() for path in (archive, copied / "f_list.cfg", copied / _HPD)}
    log_path = tmp_path / "should-not-exist.log"

    def fail(*args: object, **kwargs: object) -> None:
        pytest.fail("the offline preview must skip configuration, logging and scanner/editor setup")

    for entry in (
        "_apply_cli_configuration",
        "configure_logging",
        "selected_radio",
        "_run_favorites_editor",
    ):
        monkeypatch.setattr(cli, entry, fail)

    assert cli.main(["--log-file", str(log_path), *_preview_args(archive, copied)]) == 0
    result = capsys.readouterr()

    assert not result.err
    assert result.out.splitlines() == [
        "Read-only Favorites transfer preview (SDS100)",
        f"Profile {_PROFILE_ID}, revisions 1 to 2",
        f"Archive SHA-256 {digest}",
        f"Name Tag in {_HPD!r}, record 6",
        "Before  'Synthetic Channel'",
        "After   'Copied Dispatch'",
    ]
    assert not log_path.exists()
    assert {path: path.read_bytes() for path in original} == original
    assert sorted(path.name for path in copied.iterdir()) == [_HPD, "f_list.cfg"]


@pytest.mark.parametrize(
    ("bad_input", "message"),
    [("stale-copy", "exactly match the transfer baseline"), ("malformed-archive", "ZIP directory")],
)
def test_transfer_preview_refuses_stale_or_malformed_input(
    transfer_files: tuple[Path, Path],
    bad_input: str,
    message: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    archive, copied = transfer_files
    if bad_input == "stale-copy":
        channel = copied / _HPD
        channel.write_bytes(channel.read_bytes().replace(b"155000000", b"155001000", 1))
    else:
        archive.write_bytes(b"This is invalid transfer archive data.\n")

    assert cli.main(_preview_args(archive, copied)) == 2
    result = capsys.readouterr()
    assert result.out == ""
    assert message in result.err


@pytest.mark.parametrize("target", ["archive", "catalog", "hpd"])
@pytest.mark.parametrize("link_kind", ["symbolic", "hard"])
def test_transfer_preview_refuses_linked_input_files(
    transfer_files: tuple[Path, Path],
    tmp_path: Path,
    target: str,
    link_kind: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    archive, copied = transfer_files
    linked = {"archive": archive, "catalog": copied / "f_list.cfg", "hpd": copied / _HPD}[target]
    original = tmp_path / "linked-copy"
    linked.rename(original)
    try:
        if link_kind == "symbolic":
            linked.symlink_to(original)
        else:
            linked.hardlink_to(original)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"{link_kind} links are unavailable: {exc}")

    assert cli.main(_preview_args(archive, copied)) == 2
    result = capsys.readouterr()
    assert result.out == ""
    assert f"must not be a {link_kind} link" in result.err


def test_transfer_preview_refuses_linked_copy_root(
    transfer_files: tuple[Path, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    archive, copied = transfer_files
    linked = tmp_path / "copy-link"
    try:
        linked.symlink_to(copied, target_is_directory=True)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symbolic links are unavailable: {exc}")

    assert cli.main(_preview_args(archive, linked)) == 2
    result = capsys.readouterr()
    assert result.out == ""
    assert "Favorites directory must not be a symbolic link" in result.err


def test_transfer_preview_refuses_oversized_archive(
    transfer_files: tuple[Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    archive, copied = transfer_files
    with archive.open("wb") as output:
        output.truncate(MAX_FAVORITES_USB_TRANSFER_BYTES + 1)

    assert cli.main(_preview_args(archive, copied)) == 2
    result = capsys.readouterr()
    assert result.out == ""
    assert "byte limit exceeded" in result.err


@pytest.mark.parametrize(
    ("limit", "message"),
    [
        ("FAVORITES_PROFILE_DEFAULT_MAX_DOCUMENTS", "document limit exceeded"),
        ("FAVORITES_PROFILE_DEFAULT_MAX_SNAPSHOT_BYTES", "byte limit exceeded"),
    ],
)
def test_transfer_preview_bounds_the_copied_tree(
    transfer_files: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    limit: str,
    message: str,
) -> None:
    archive, copied = transfer_files
    (copied / "other.hpd").write_bytes(b"")
    monkeypatch.setattr(favorites_profile_store, limit, 1)

    assert cli.main(_preview_args(archive, copied)) == 2
    result = capsys.readouterr()
    assert result.out == ""
    assert message in result.err
