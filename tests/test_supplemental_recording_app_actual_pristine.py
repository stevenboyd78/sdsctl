"""Actual original service cancellation and pristine recovery, without recording.

Owned normal/candidate and native worker exits and file reads are real. Initial
CLI/App metadata and restored health are synthetic. Independent peer native
custody is supplied only by the explicit observer factory; installed supervision
is NOT supplied by this test. No live devices.
The shared helper also serves the explicitly abandoned-recording tests; that
route can also select its separately owned observer factory before the first action.
"""

import wave
from contextlib import ExitStack, contextmanager
from types import SimpleNamespace

import pytest

from . import test_supplemental_recording_app_actual_dispatch as dispatch
from ._supplemental_failure_diagnostics import failure_locations
from ._supplemental_fixture_clock import compressed_scheduler_time, read_fixture_clock

service, recovery = dispatch.service, dispatch.recovery
actual, driver, m, launch = service.actual, service.driver, service.m, service.launch
bwrap, staged, mapped = service.bwrap, service.staged, service.mapped
layout, image_umask, supervised = service.layout, service.image_umask, service.supervised
image, configured = service.image, service.configured
candidate, app, native = service.candidate, service.app, service.native
launch_case, driver_case, dispatched = (
    dispatch.launch_case,
    dispatch.driver_case,
    dispatch.dispatched,
)
pytestmark = service.pytestmark


@pytest.mark.parametrize("fault", [None, "live_init", "new_file"])
def test_original_service_recovers_pristine_files_after_actual_cancel_and_owned_exits(
    dispatched, mapped, staged, monkeypatch, fault
):
    run_closed(dispatched, mapped, staged, monkeypatch, fault=fault)


def run_closed(
    s,
    mapped,
    staged,
    monkeypatch,
    *,
    fault=None,
    preserved=False,
    observer_factory=None,
    observer_time_modules=(),
):
    from . import test_supplemental_recording_app_driver_dispatch as initial

    actual.route_recordings(s, mapped, monkeypatch)
    with actual.actual.native_engine(
        s,
        mapped,
        staged,
        None,
        monkeypatch,
        controller=True,
        operator_capture=True,
        recording=preserved,
        fault="lost_completed" if preserved else None,
    ) as io:
        audit = launch.engine.Endpoint()
        s.endpoint = io.endpoint
        waits, attempts, errors = [], [], []

        def advance(seconds):
            assert seconds == 0.25 and len(waits) < 8
            phase = s.journal.machine.state.phase
            waits.append(phase)
            if attempts:
                if errors:
                    raise errors[0]
                if fault is not None:
                    assert not s.cycle.created and not s.cycle.native_calls
                    if fault == "live_init":
                        owner = s.driver.recording if preserved else s.driver.native
                        assert not s.witness.exited() and owner.reader is None
                        assert not owner.recovery_attempted
                    driver.expire(s, monkeypatch)
                    return
                owner = s.driver.recording if preserved else s.driver.native
                assert not owner.uncertain, "Original failure route lost exit evidence"
                s.cycle.wait(seconds)
                return
            if phase != "candidate_idle":
                return
            attempts.append(True)
            s.witness = s.session.processes.witnesses[m.base.CANDIDATE]
            prepare_candidate = m.AppService.prepare_candidate
            verify_ledger = m.AppNativePhase._ledger
            observe_candidate = m.AppService._observe_candidate
            publish_launch = m.inputs.publish_launch
            sample = m.execution.AppLaunch._sample
            first_sample_at = None

            def stable_prepare_candidate(owner, **profile):
                # Candidate preparation is a parent-only read of the retained
                # service and clock. Exclude shared-runner latency here without
                # changing the later cross-process launch deadlines.
                with compressed_scheduler_time(
                    monkeypatch,
                    time_modules=(m, m.operator),
                    clock_module=launch.plans.clock,
                    witness=s.startup.clock,
                ):
                    return prepare_candidate(owner, **profile)

            def stable_verify_ledger(owner):
                # Ledger verification is a parent-only read in this broad
                # composition. Exclude a shared-runner pause from its bounded
                # file scan while direct ledger deadline suites retain the
                # unchanged production horizon.
                with compressed_scheduler_time(
                    monkeypatch,
                    time_modules=(m, launch.binding, launch.binding.protected.evidence),
                ):
                    return verify_ledger(owner)

            def stable_observe_candidate(owner):
                # The independent observer process retains its real clock.
                # Compress only the parent App and Link policy callback
                # brackets; direct deadline suites keep the unchanged
                # production limits.
                with compressed_scheduler_time(
                    monkeypatch,
                    time_modules=(m, *observer_time_modules),
                ):
                    return observe_candidate(owner)

            def stable_publish(*args, **kwargs):
                # The qualification passes its absolute deadlines to the
                # parent-side environment and file readers. Use one fixture
                # clock in both the callers and readers, before native launch.
                try:
                    with compressed_scheduler_time(
                        monkeypatch,
                        time_modules=(
                            m.inputs,
                            launch,
                            launch.runtime,
                            launch.binding.protected.evidence,
                        ),
                    ):
                        return publish_launch(*args, **kwargs)
                except Exception as error:
                    locations = failure_locations(error)
                    if locations:
                        print("Native publication refusal locations (no values):\n" + locations)
                    raise

            def stable_sample(owner, phase):
                nonlocal first_sample_at
                evidence, observation, machine, observed_at = sample(owner, phase)
                if first_sample_at is None:
                    first_sample_at = observed_at
                return evidence, observation, machine, first_sample_at

            monkeypatch.setattr(m.AppService, "prepare_candidate", stable_prepare_candidate)
            monkeypatch.setattr(m.AppNativePhase, "_ledger", stable_verify_ledger)
            monkeypatch.setattr(m.AppService, "_observe_candidate", stable_observe_candidate)
            monkeypatch.setattr(m.inputs, "publish_launch", stable_publish)
            monkeypatch.setattr(m.execution.AppLaunch, "_sample", stable_sample)
            # Startup needs fresh real clock windows. Take a new raw sample
            # if the runner is descheduled inside one five-millisecond window.
            # Witness continuity and the native peer's deadlines still apply.
            clock = launch.plans.clock
            raw_read = clock.read
            with monkeypatch.context() as patch:
                patch.setattr(clock, "read", lambda: read_fixture_clock(clock, read=raw_read))
                service.start_native(s, mapped, io, audit)
            # Original failure readers require the caller-prepared private
            # progress directory even when no active sample was requested.
            (s.plan.root / "recording-progress").mkdir(mode=0o700)
            if preserved:
                assert s.driver.start_recording()
                for index in range(8):
                    mapped.rtsp.packets.sendto(
                        actual.actual.io.child.construction.make_rtp(
                            bytes(range(160)), sequence=100 + index, timestamp=1000 + index * 160
                        ),
                        mapped.rtsp.target,
                    )
                assert s.driver.abandon_recording()
                assert s.driver.recording.abandoned and not s.driver.recording.finish_attempted
                assert s.ledger.state.closed and s.ledger.state.acknowledgment is None
                read_preserved = s.driver.recording._preserved_reader

                def observed_preserved():
                    try:
                        return read_preserved()
                    except BaseException as error:
                        errors.append(error)
                        raise

                monkeypatch.setattr(s.driver.recording, "_preserved_reader", observed_preserved)
            else:
                # This broad composition verifies actual cancellation, owned
                # exits and pristine recovery rather than the production
                # clock-read cutoff. Exclude an unrelated shared-runner pause
                # from the retained service-custody read; direct clock suites
                # keep the exact production deadline.
                with compressed_scheduler_time(
                    monkeypatch,
                    clock_module=launch.plans.clock,
                    witness=s.startup.clock,
                ):
                    assert s.driver.cancel_native()
                if observer_factory is not None:
                    assert s.observer.exchanges == ["dispatch"] * 4 + ["candidate", "native"]
            # Real owned transport EOF, not substituted worker-exit methods.
            io.worker.join(timeout=8)
            assert not io.worker.is_alive() and not io.errors
            assert io.operator.returncode == (0 if preserved else 70)
            assert io.begun is preserved
            if not preserved:
                assert s.driver.recording is None and not s.driver.recording_attempted
                assert s.ledger.state.count == 1 and not s.ledger.state.closed
            # Bounded terminal inspections; every request must be the same exec.
            io.handlers.extend([io.exited_metadata] * 24)
            native_phase = s.driver.native
            c = s.cycle = SimpleNamespace(s=s, host=None, operator=native_phase.operator)
            s.cleanup.enter_context(
                contextmanager(driver.platform.setup_cycling)(
                    c,
                    monkeypatch,
                    read_clock=s.service._now,
                    session=s.session,
                    cli_container=s.transfer_io.cli,
                )
            )
            monkeypatch.setattr(
                s.session.processes,
                "reconcile",
                m.begin.TrackedProcesses.reconcile.__get__(s.session.processes),
            )
            if fault != "live_init":
                s.child.stdin.close()
                assert s.child.wait(timeout=3) == 0 and s.witness.exited()
                assert native_phase.operator._actors() == frozenset(
                    ("init", "guardian", "native", "watchdog")
                )
                c.candidate = m.base.App(s.plan.candidate.pin, "stopped")
            if fault == "new_file":
                (mapped.recordings / "unexpected-fixture.wav").write_bytes(
                    b"preserve this evidence"
                )

        def wait(seconds):
            try:
                return advance(seconds)
            except BaseException as error:
                errors.append(error)
                raise

        resources = ExitStack()
        try:
            observer = None
            if observer_factory is not None:
                observer = resources.enter_context(observer_factory(s, io, monkeypatch))
            initial.request(s)
            try:
                result = s.driver.run(wait)
            except m.operator.UnconfirmedOperator:
                if errors:
                    raise errors[0] from None
                raise
            assert not errors and result.phase == ("complete" if fault is None else "review")
            assert attempts == [True]
            phase = s.driver.recording if preserved else s.driver.native
            if fault is None:
                assert type(phase.reader) is (
                    m.begin.worker_exit.reconcile.Preserved
                    if preserved
                    else m.begin.worker_exit.reconcile.NeverAuthorized
                )
                assert phase.reader.closed and phase.reader.collected.artifact is None
                assert s.cycle.created == [driver.platform.h.CONTROL["starting_normal"]]
                assert s.cycle.native_calls == ["e" * 64]
            else:
                assert not s.cycle.created and not s.cycle.native_calls
                assert s.journal.machine.state.reason != "restored"
                if fault == "new_file":
                    assert phase.reader.failed and phase.reader.closed
                    assert (
                        mapped.recordings / "unexpected-fixture.wav"
                    ).read_bytes() == b"preserve this evidence"
            assert phase.operator.closed and s.run.closed
            assert s.transfer_io.started == ["1" * 64, "2" * 64]
            assert s.journal.machine.state.recording_outcome == (
                "unconfirmed" if preserved else "not_attempted"
            )
            if preserved:
                assert s.journal.machine.state.authorization_generation == s.run.pins.generation
                assert s.ledger.state.closed and s.ledger.state.acknowledgment is None
                assert phase.completion is None and not phase.finish_attempted
                recordings = list(mapped.recordings.glob("sdsctl-acceptance-*.wav"))
                assert len(recordings) == 1
                with wave.open(str(recordings[0]), "rb") as saved:
                    assert saved.getnframes() == 1280
                if fault is None:
                    assert s.journal.machine.state.files_stage == "retained"
            else:
                assert s.journal.machine.state.files_stage == "pristine"
                assert s.journal.machine.state.authorization_generation is None
                assert s.driver.recording is s.run.begin_owner is None
                assert s.ledger.state.count == 1 and not s.ledger.state.closed
            assert 6 < len(io.requests) <= 30
            if not preserved:
                assert not tuple((s.case_root / "receipts").iterdir())
            assert not mapped.scanner.reads
            assert (mapped.recordings / "previous.wav").read_bytes() == b"old evidence unchanged"
            if fault != "new_file" and not preserved:
                assert list(mapped.recordings.iterdir()) == [mapped.recordings / "previous.wav"]
            if observer is not None:
                observer.verify(fault=fault)
            driver.assert_owners(s)
        finally:
            resources.close()
            audit.close()
