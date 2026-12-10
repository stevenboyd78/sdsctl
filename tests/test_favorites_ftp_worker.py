import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from sds200 import favorites_ftp_worker as worker
from sds200.favorites_profile_store import (
    FavoritesProfileSnapshotError,
    FavoritesProfileStoreLimits,
)
from sds200.favorites_storage import FavoritesStorageDocument, FavoritesStorageSnapshot
from sds200.favorites_storage_ftp import (
    FavoritesFtpReadConfiguration,
    FavoritesFtpReadCredential,
    FavoritesFtpStorageError,
    FavoritesFtpStorageSource,
)

_SECRET = "synthetic read password"
_LIMITS = FavoritesProfileStoreLimits(max_documents=1, max_snapshot_bytes=16)
_SNAPSHOT = FavoritesStorageSnapshot(
    b"catalog\r\n", (FavoritesStorageDocument("f_000001.hpd", b"\x00\n"),),
)


def _source() -> FavoritesFtpStorageSource:
    return FavoritesFtpStorageSource(
        FavoritesFtpReadConfiguration(
            "scanner.example", "/favorites", FavoritesFtpReadCredential("reader", "FTP_FIXTURE"),
        ),
        secret_resolver=lambda _variable: _SECRET,
    )


def test_worker_returns_exact_binary_snapshot_via_private_input(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    def read(source, *, limits):
        assert source.resolve_read_password() == _SECRET
        assert source.configuration.host == "scanner.example"
        assert limits == _LIMITS
        return _SNAPSHOT

    def launch(command, *, input, stdout, stderr, timeout, check):
        assert command == [sys.executable, "-m", "sds200.favorites_ftp_worker"]
        assert stdout == subprocess.PIPE and stderr == subprocess.DEVNULL
        assert 0 < timeout <= 10 and check is False
        assert _SECRET not in " ".join(command)
        assert json.loads(input)["password"] == _SECRET
        monkeypatch.setattr(sys, "stdin", io.StringIO(input.decode()))
        assert worker._run_worker() == 0
        output = capsys.readouterr().out
        assert _SECRET not in output
        return subprocess.CompletedProcess(command, 0, output.encode())

    monkeypatch.setattr(worker, "read_favorites_ftp_profile_snapshot", read)
    monkeypatch.setattr(worker.subprocess, "run", launch)
    snapshot = worker.read_favorites_ftp_snapshot_before(
        _source(), limits=_LIMITS, deadline=time.monotonic() + 10,
    )
    assert snapshot == _SNAPSHOT


@pytest.mark.parametrize(
    ("status", "error"),
    (
        (1, FavoritesFtpStorageError),
        (2, FavoritesProfileSnapshotError),
        (0, FavoritesFtpStorageError),
    ),
)
def test_worker_redacts_child_failures(
    monkeypatch: pytest.MonkeyPatch, status: int, error: type[Exception],
) -> None:
    monkeypatch.setattr(
        worker.subprocess, "run",
        lambda command, **_kwargs: subprocess.CompletedProcess(command, status, _SECRET.encode()),
    )
    with pytest.raises(error) as captured:
        worker.read_favorites_ftp_snapshot_before(
            _source(), limits=_LIMITS, deadline=time.monotonic() + 10,
        )
    assert _SECRET not in str(captured.value)


def test_expired_read_does_not_launch_child(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        worker.subprocess, "run", lambda *_args, **_kwargs: pytest.fail("Transport started"),
    )
    with pytest.raises(TimeoutError):
        worker.read_favorites_ftp_snapshot_before(
            _source(), limits=_LIMITS, deadline=time.monotonic() - 1,
        )


@pytest.mark.skipif(os.name != "posix", reason="Verifies POSIX child reaping")
def test_deadline_terminates_and_reaps_a_stalled_worker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    pid_file = tmp_path / "child.pid"
    run = subprocess.run
    payload = (
        "import os, pathlib, sys, time\n"
        "sys.stdin.buffer.read()\n"
        "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))\n"
        "time.sleep(60)\n"
    )

    def stalled_worker(_command, **options):
        return run([sys.executable, "-c", payload, str(pid_file)], **options)

    monkeypatch.setattr(worker.subprocess, "run", stalled_worker)
    with pytest.raises(TimeoutError):
        worker.read_favorites_ftp_snapshot_before(
            _source(), limits=_LIMITS, deadline=time.monotonic() + 1,
        )
    pid = int(pid_file.read_text())
    with pytest.raises(ChildProcessError):
        os.waitpid(pid, os.WNOHANG)
