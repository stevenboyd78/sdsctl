from __future__ import annotations

from pathlib import Path

import pytest

from sds200 import cli
from sds200.favorites_profile_store import FavoritesProfileCompatibility, FavoritesProfileStore

_FIXTURES = Path(__file__).parent / "fixtures" / "favorites"


@pytest.fixture
def copied_tree(tmp_path: Path) -> Path:
    directory = tmp_path / "favorites_lists"
    directory.mkdir()
    (directory / "f_list.cfg").write_bytes((_FIXTURES / "synthetic-f_list.cfg").read_bytes())
    (directory / "f_000001.hpd").write_bytes((_FIXTURES / "synthetic-favorites.hpd").read_bytes())
    return directory


def _arguments(source: Path, destination: Path, *, name: str = "Portable radio") -> list[str]:
    return [
        "favorites", "import-profile",
        "--copied-tree", str(source),
        "--favorites-profile-directory", str(destination),
        "--name", name,
        "--compatibility", "sds100",
    ]


def test_import_seeds_revision_one_and_preserves_exact_input(
    copied_tree: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def reject_scanner(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Copied Favorites import must not select a scanner.")

    monkeypatch.setattr(cli, "selected_radio", reject_scanner)
    destination = tmp_path / "profiles"
    catalog = (copied_tree / "f_list.cfg").read_bytes()
    document = (copied_tree / "f_000001.hpd").read_bytes()

    assert cli.main(_arguments(copied_tree, destination), environ={}) == 0
    assert "Imported Portable radio (SDS100) at revision 1" in capsys.readouterr().out
    with FavoritesProfileStore(destination) as store:
        (summary,) = store.list_profiles()
        assert summary.compatibility is FavoritesProfileCompatibility.SDS100
        assert summary.revision == summary.revision_count == 1
        imported = store.get_profile(summary.profile_id)
        assert imported.snapshot.catalog_bytes == catalog
        assert imported.snapshot.documents[0].filename == "f_000001.hpd"
        assert imported.snapshot.documents[0].content == document
    assert (copied_tree / "f_list.cfg").read_bytes() == catalog
    assert (copied_tree / "f_000001.hpd").read_bytes() == document
    assert {path.name for path in copied_tree.iterdir()} == {"f_list.cfg", "f_000001.hpd"}

    assert cli.main(_arguments(copied_tree, destination, name="Portable Radio"), environ={}) == 2
    assert "name is already in use" in capsys.readouterr().err
    with FavoritesProfileStore(destination) as store:
        assert store.list_profiles() == (summary,)
        assert store.get_profile(summary.profile_id) == imported


def test_import_refuses_missing_hpd_before_creating_the_store(
    copied_tree: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    (copied_tree / "f_000001.hpd").unlink()
    destination = tmp_path / "profiles"

    assert cli.main(_arguments(copied_tree, destination), environ={}) == 2
    assert "references missing HPD files" in capsys.readouterr().err
    assert not destination.exists()


def test_import_refuses_profile_storage_inside_the_input_tree(
    copied_tree: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    destination = copied_tree / "profiles"
    assert cli.main(_arguments(copied_tree, destination), environ={}) == 2
    assert "outside the copied Favorites directory" in capsys.readouterr().err
    assert not destination.exists()


def test_import_refuses_symlinks_in_the_copied_tree(
    copied_tree: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "outside.hpd"
    document = copied_tree / "f_000001.hpd"
    document.rename(target)
    document.symlink_to(target)
    destination = tmp_path / "profiles"

    assert cli.main(_arguments(copied_tree, destination), environ={}) == 2
    assert "must not be a symbolic link" in capsys.readouterr().err
    assert not destination.exists()
