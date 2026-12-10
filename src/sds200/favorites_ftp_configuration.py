"""Load an administrator-owned manifest for one read-only Favorites FTP source."""

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path

from .exceptions import ConfigurationError
from .favorites_profile_import import FavoritesFtpProfileSource
from .favorites_storage_ftp import (
    FAVORITES_FTP_DEFAULT_PORT,
    FAVORITES_FTP_DEFAULT_TIMEOUT,
    FavoritesFtpReadConfiguration,
    FavoritesFtpReadCredential,
    FavoritesFtpStorageSource,
)
from .service_configuration import _read_manifest

_REQUIRED = {"label", "host", "favorites_directory", "username", "password_environment_variable"}
_OPTIONAL = {"port", "timeout"}
_INVALID_FIELDS = "Favorites FTP source manifest has invalid source fields."


def load_favorites_ftp_source_configuration(
    path: Path, *, environ: Mapping[str, str] | None = None,
) -> FavoritesFtpProfileSource:
    """Load the source settings without opening a connection or resolving its secret."""
    try:
        _, contents = _read_manifest(path)
    except ConfigurationError:
        raise ConfigurationError(
            "Favorites FTP source requires an absolute private manifest with mode 0600.",
        ) from None
    try:
        document = tomllib.loads(contents)
    except (tomllib.TOMLDecodeError, RecursionError):
        raise ConfigurationError("Favorites FTP source manifest must be valid TOML.") from None

    version = document.get("version")
    if set(document) != {"version", "source"} or type(version) is not int or version != 1:
        raise ConfigurationError(
            "Favorites FTP source manifest needs version 1 and a source table.",
        )
    source = document["source"]
    if (
        not isinstance(source, dict)
        or not _REQUIRED <= source.keys() <= _REQUIRED | _OPTIONAL
        or not all(isinstance(source[key], str) for key in _REQUIRED)
    ):
        raise ConfigurationError(_INVALID_FIELDS)

    environment = os.environ if environ is None else environ
    try:
        credential = FavoritesFtpReadCredential(
            source["username"], source["password_environment_variable"],
        )
        configuration = FavoritesFtpReadConfiguration(
            source["host"], source["favorites_directory"], credential,
            port=source.get("port", FAVORITES_FTP_DEFAULT_PORT),
            timeout=source.get("timeout", FAVORITES_FTP_DEFAULT_TIMEOUT),
        )
        return FavoritesFtpProfileSource(
            source["label"],
            FavoritesFtpStorageSource(configuration, secret_resolver=environment.__getitem__),
            isolated_read=True,
        )
    except (TypeError, ValueError):
        raise ConfigurationError(_INVALID_FIELDS) from None
