from contextlib import contextmanager
from traceback import format_exception_only
from types import SimpleNamespace

import pytest

import tests

from . import _staged_passive_pipeline as staged


@pytest.mark.parametrize(
    ("stderr", "expected"),
    [
        (b"Staged pipeline fixture phase: outer setup\n", "outer setup"),
        (b"Staged pipeline fixture phase: dynamic fixture\r\n", "dynamic fixture"),
        (b"Staged pipeline fixture phase: static build", None),
        (b"Staged pipeline fixture phase: /private/path\n", None),
        (b"prefix Staged pipeline fixture phase: ubsan fixture\n", None),
        (
            b"Staged pipeline fixture phase: static build\n"
            b"Staged pipeline fixture phase: static fixture\n",
            None,
        ),
        (b"x" * 65535 + b"\nStaged pipeline fixture phase: dynamic build\n", None),
    ],
)
def test_staged_phase_report_accepts_only_complete_unambiguous_labels(stderr, expected):
    assert staged.staged_failure_phase(stderr) == expected


@pytest.mark.parametrize(
    "failure_phase",
    [None, "direct launcher build", "static build", "ubsan fixture"],
)
def test_staged_phase_notes_with_inert_fixtures(monkeypatch, tmp_path, failure_phase):
    root = tmp_path / "stage"
    root.mkdir()
    error = AssertionError("private fixture details")
    entered = []
    exited = []

    def direct_launcher(_factory):
        if failure_phase == "direct launcher build":
            raise error
        return "launcher"

    def binary(_factory, request):
        if failure_phase == f"{request.param} build":
            raise error
        return request.param

    @contextmanager
    def fixture(_temporary, *, binary):
        entered.append(binary)
        try:
            yield "joined", "patches", "reviewed"
        finally:
            exited.append(binary)

    def exercise(binary, *_args):
        if failure_phase == f"{binary} fixture":
            raise error

    pipeline = SimpleNamespace(
        direct_launcher=SimpleNamespace(__wrapped__=direct_launcher),
        binary=SimpleNamespace(__wrapped__=binary),
        original_pipeline_fixture=fixture,
        exercise_original_observer_pipeline=exercise,
    )
    monkeypatch.setattr(tests, "test_supplemental_observer_pipeline", pipeline, raising=False)

    if failure_phase is None:
        assert staged.run_pipeline(root) == ["dynamic", "static", "ubsan"]
        assert entered == exited == ["dynamic", "static", "ubsan"]
    else:
        with pytest.raises(AssertionError) as caught:
            staged.run_pipeline(root)
        assert caught.value is error
        stderr = "".join(format_exception_only(caught.type, caught.value)).encode()
        assert staged.staged_failure_phase(stderr) == failure_phase
        assert entered == exited
