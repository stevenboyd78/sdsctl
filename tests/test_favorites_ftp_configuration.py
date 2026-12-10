from pathlib import Path

import pytest

from sds200.exceptions import ConfigurationError
from sds200.favorites_ftp_configuration import load_favorites_ftp_source_configuration

SOURCE = """version = 1

[source]
label = "home-sds200"
host = "scanner.example"
favorites_directory = "/BCDx36HP/favorites_lists"
username = "reader"
password_environment_variable = "SDSCTL_FAVORITES_READER_PASSWORD"
"""


def _manifest(directory: Path, text: str = SOURCE) -> Path:
    path = directory / "favorites-source.toml"
    path.write_text(text, encoding="utf-8")
    path.chmod(0o600)
    return path


def test_source_manifest_uses_defaults_and_resolves_only_on_read(tmp_path: Path) -> None:
    environment: dict[str, str] = {}
    source = load_favorites_ftp_source_configuration(_manifest(tmp_path), environ=environment)
    assert source.label == "home-sds200"
    assert source.isolated_read is True
    configuration = source.storage.configuration
    assert configuration.host == "scanner.example"
    assert configuration.favorites_directory == "/BCDx36HP/favorites_lists"
    assert configuration.port == 21 and configuration.timeout == 10.0
    variable = configuration.credential.password_environment_variable
    assert variable == "SDSCTL_FAVORITES_READER_PASSWORD"
    environment[variable] = "synthetic password"
    assert source.storage.secret_resolver(variable) == "synthetic password"
    assert "synthetic password" not in repr(source)


def test_source_manifest_accepts_explicit_port_and_timeout(tmp_path: Path) -> None:
    source = load_favorites_ftp_source_configuration(
        _manifest(tmp_path, SOURCE + "port = 2121\ntimeout = 2.5\n"),
    )
    assert source.storage.configuration.port == 2121
    assert source.storage.configuration.timeout == 2.5


@pytest.mark.parametrize(
    "contents",
    (
        SOURCE.replace("version = 1", "version = 2"),
        SOURCE.replace("version = 1", "version = true"),
        SOURCE.replace("label =", "other_label ="),
        SOURCE.replace('label = "home-sds200"', 'label = "HOUSE"'),
        SOURCE + 'password = "must-not-be-printed"\n',
        SOURCE + 'host = "must-not-be-printed"\n',
        SOURCE + "timeout = nan\n",
        SOURCE + "port = true\n",
        SOURCE + '[source.second]\nlabel = "other"\n',
    ),
)
def test_source_manifest_rejects_invalid_or_secret_fields(tmp_path: Path, contents: str) -> None:
    with pytest.raises(ConfigurationError, match="Favorites FTP source manifest") as captured:
        load_favorites_ftp_source_configuration(_manifest(tmp_path, contents))
    assert "must-not-be-printed" not in str(captured.value)


@pytest.mark.parametrize("path_kind", ("relative", "symlink", "group-readable", "oversize"))
def test_source_manifest_requires_a_private_bounded_regular_file(
    tmp_path: Path, path_kind: str,
) -> None:
    path = _manifest(tmp_path)
    if path_kind == "relative":
        path = Path(path.name)
    elif path_kind == "symlink":
        link = tmp_path / "link.toml"
        link.symlink_to(path)
        path = link
    elif path_kind == "group-readable":
        path.chmod(0o640)
    else:
        path.write_text(SOURCE + "#" * (64 * 1024), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="absolute private manifest"):
        load_favorites_ftp_source_configuration(path)
