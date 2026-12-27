"""Report the operand of a refused helper environment check in selected tests."""

import sys
from contextlib import contextmanager
from types import SimpleNamespace


@contextmanager
def original_helper_diagnostic(launch, witnesses, monkeypatch, *, before_after=False):
    runtime = launch.runtime
    collect_environment = runtime._collect_process_environment.__code__
    collect_helper = launch.HelperQualification._collect_before.__code__
    original_time = runtime.time.monotonic
    refusal = None

    def location(frame):
        # This guard is also called before the first read and after comparison.
        # Match the check immediately after the first read.
        caller = frame.f_back
        if frame.f_lineno != 349 or caller.f_code is not collect_environment:
            return None
        if caller.f_lineno != 373:
            return None
        original = frame.f_locals.get("witness")
        role = next((name for name, witness in witnesses.items() if original is witness), None)
        if role is None:
            return None
        if before_after:
            host = caller.f_back.f_back.f_back
            if host.f_code is not collect_helper:
                return None
            phase = {1460: "first", 1473: "second"}.get(host.f_lineno)
            if phase is None:
                return None
            return f" ({role}, {phase} environment collection)"
        return ""

    def observe_time():
        nonlocal refusal
        sampled = original_time()
        frame = sys._getframe(1)
        if (where := location(frame)) is not None:
            deadline = frame.f_locals.get("deadline")
            if deadline is not None and sampled >= deadline:
                refusal = f"Original helper environment guard{where}: deadline expired"
        return sampled

    def observe_exit(original_exit):
        def exited():
            nonlocal refusal
            result = original_exit()
            if result and (where := location(sys._getframe(1))) is not None:
                refusal = f"Original helper environment guard{where}: original witness exited"
            return result

        return exited

    with monkeypatch.context() as diagnostic:
        # Read only the clock sample and liveness result the guard already uses.
        diagnostic.setattr(runtime, "time", SimpleNamespace(monotonic=observe_time))
        for witness in witnesses.values():
            diagnostic.setattr(witness, "exited", observe_exit(witness.exited))
        try:
            yield
        except launch.UnconfirmedHostLaunch as error:
            if refusal is not None:
                error.add_note(refusal)
            raise
