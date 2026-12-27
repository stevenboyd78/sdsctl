from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from shutil import copytree

import pytest
from textual.containers import Grid, Vertical
from textual.widgets import Button, Input, Static, Tree

from sds200 import (
    FavoritesEditorError,
    FavoritesEditorSession,
    FavoritesEditorSourceKind,
    FavoritesEditorWriteResult,
    FavoritesExternalFieldObservation,
    FavoritesExternalFieldObservationState,
    FavoritesExternalRecordObservation,
    FavoritesNavigationPath,
    FavoritesStorageDocument,
    FavoritesStorageSnapshot,
    FavoritesWritePlan,
    cli,
    favorites_editor,
    favorites_editor_tui,
)
from sds200 import favorites_write_usb as usb
from sds200.favorites_editor_tui import FavoritesEditorApp
from sds200.favorites_write_usb import FavoritesUsbWriteExecutionError
from tests.test_favorites_editor import _CompletedUsbReloadStorage
from tests.test_favorites_editor_external_execution import _controller_plan
from tests.test_favorites_editor_external_preview import _controller, _observation
from tests.test_favorites_write_usb import _symlink_or_skip, _usb_write_fixture, _write_mountinfo

_FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "favorites"


class _ReadOnlyTestStorage:
    kind = FavoritesEditorSourceKind.COPIED_TREE

    def __init__(self, path: Path) -> None:
        self.requested_path = path
        self._snapshot = FavoritesStorageSnapshot(
            catalog_bytes=(_FIXTURE_ROOT / "synthetic-f_list.cfg").read_bytes(),
            documents=(
                FavoritesStorageDocument(
                    filename="f_000001.hpd",
                    content=(_FIXTURE_ROOT / "synthetic-favorites.hpd").read_bytes(),
                ),
            ),
        )

    @property
    def favorites_directory(self) -> Path:
        return self.requested_path

    def read_snapshot(self) -> FavoritesStorageSnapshot:
        return self._snapshot

    def execute(self, plan: FavoritesWritePlan) -> FavoritesEditorWriteResult:
        raise AssertionError("This UI test must not execute a write.")


def _app(tmp_path: Path) -> FavoritesEditorApp:
    session = FavoritesEditorSession.open(_ReadOnlyTestStorage(tmp_path.resolve()))
    return FavoritesEditorApp(session)


def _import_observation() -> FavoritesExternalRecordObservation:
    observation = _observation()
    return replace(
        observation,
        fields=(
            *observation.fields,
            FavoritesExternalFieldObservation(
                "frequency",
                FavoritesExternalFieldObservationState.VALUE,
                "154250000",
            ),
        ),
    )


def test_tui_mounts_complete_tree_and_searches_names(tmp_path: Path) -> None:
    async def exercise() -> None:
        app = _app(tmp_path)

        async with app.run_test(size=(140, 50)) as pilot:
            tree = app.query_one("#favorites-tree", Tree)
            assert tree.root.children
            records = app.query_one("#records-tree", Tree)
            assert tuple(str(child.label) for child in records.root.children) == (
                "f_list.cfg",
                "f_000001.hpd",
            )

            app.query_one("#search", Input).value = "dispatch"
            await pilot.pause()

            results = str(app.query_one("#search-results", Static).render())
            assert "Synthetic Dispatch" in results

    asyncio.run(exercise())


def test_tui_assisted_controls_remain_labeled_at_constrained_size(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        app = _app(tmp_path)

        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()

            guidance = str(app.query_one("#external-import-guidance", Static).render())
            assert "select one compatible local C-Freq or TGID template" in guidance

            field_controls = app.query_one("#external-field-controls", Grid)
            record_controls = app.query_one("#external-record-controls", Vertical)
            assert field_controls.region.height >= 3
            assert record_controls.region.height >= 18

            for control_id in (
                "external-use",
                "external-local",
                "external-detach",
                "external-import-prepare",
                "external-import-adopt",
                "external-ignore",
                "external-delete",
                "external-keep-record",
                "external-detach-record",
            ):
                button = app.query_one(f"#{control_id}", Button)
                assert button.region.height >= 3
                assert button.region.width == record_controls.content_region.width or (
                    control_id in {"external-use", "external-local", "external-detach"}
                    and button.region.width > 0
                )

    asyncio.run(exercise())


def test_tui_edit_is_in_memory_and_review_requires_separate_token(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        app = _app(tmp_path)
        path = FavoritesNavigationPath((2, 2, 4, 5))

        async with app.run_test(size=(140, 50)) as pilot:
            app.selected_path = path
            app.query_one("#edit-name", Input).value = "TUI Rename"
            app.action_rename()
            await pilot.pause()

            assert app.session.node(path).name == "TUI Rename"
            assert app.session.has_changes
            assert app.query_one("#confirmation", Input).value == ""

            app.action_review()
            await pilot.pause()

            status = str(app.query_one("#status", Static).render())
            plan = str(app.query_one("#plan", Static).render())
            assert "Exact plan reviewed" in status
            assert "Confirmation token:" in status
            assert "f_000001.hpd replaced" in plan
            assert "Synthetic Channel" in plan
            assert "TUI Rename" in plan
            assert app.query_one("#confirmation", Input).value == ""

    asyncio.run(exercise())


def test_tui_reset_discards_without_writing(tmp_path: Path) -> None:
    async def exercise() -> None:
        app = _app(tmp_path)
        path = FavoritesNavigationPath((2, 2, 4, 5))

        async with app.run_test(size=(140, 50)) as pilot:
            app.selected_path = path
            app.query_one("#edit-name", Input).value = "Temporary"
            app.action_rename()
            app.action_reset_edits()
            await pilot.pause()

            assert app.session.node(path).name == "Synthetic Channel"
            assert not app.session.has_changes
            assert "discarded" in str(app.query_one("#status", Static).render())

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "phase", ["recovery_required", "recovery_in_progress", "completed", None],
    ids=["required", "in-progress", "completed-without-report", "generic"],
)
def test_manual_usb_cli_renders_recovery_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str | None,
) -> None:
    host_state = tmp_path / "private-state"
    baseline = _ReadOnlyTestStorage(tmp_path).read_snapshot()
    mountinfo, dev_block, target, favorites = _usb_write_fixture(
        tmp_path, catalog=baseline.catalog_bytes,
    )
    document, = baseline.documents
    (favorites / document.filename).write_bytes(document.content)
    operation_id = "a" * 64
    manifest = host_state / "operations" / operation_id / "rollback.json"
    generic_error = "Verified Favorites USB execution could not complete its durable workflow."
    calls: list[FavoritesWritePlan] = []
    open_usb = favorites_editor.open_favorites_usb_editor

    def open_fixture(path: Path, *, host_state_directory: Path) -> FavoritesEditorSession:
        return open_usb(
            path, host_state_directory=host_state_directory, mountinfo_path=mountinfo,
            sys_dev_block_directory=dev_block,
        )

    def reject_execution(
        plan: FavoritesWritePlan, path: Path, mountinfo_path: Path, **kwargs: object,
    ) -> None:
        assert path == target
        assert mountinfo_path == mountinfo
        assert kwargs == {
            "sys_dev_block_directory": dev_block,
            "host_state_directory": host_state,
            "expected_preflight": usb.preflight_favorites_usb_write(
                plan, path, mountinfo, sys_dev_block_directory=dev_block,
            ),
        }
        calls.append(plan)
        raise FavoritesUsbWriteExecutionError(
            f"Private diagnostic detail: {manifest}" if phase else generic_error,
            operation_id=operation_id,
            report_path=None,
            recovery_status="unverified" if phase and phase != "completed" else None,
            rollback_manifest_path=manifest if phase else None,
            last_verified_rollback_phase=phase,
        )

    def launch(session: FavoritesEditorSession) -> None:
        async def exercise() -> None:
            app = FavoritesEditorApp(session)
            async with app.run_test(size=(140, 50)):
                assert session.storage.kind is FavoritesEditorSourceKind.USB
                app.selected_path = FavoritesNavigationPath((2, 2, 4, 5))
                app.query_one("#edit-name", Input).value = "Local rename"
                app.action_rename()
                app.action_review()
                review = session.review()
                status = app.query_one("#status", Static)
                confirmation = app.query_one("#confirmation", Input)
                assert "Exact plan reviewed" in str(status.render())
                assert not calls

                confirmation.value = "wrong"
                app.action_execute()
                assert "confirmation is stale" in str(status.render())
                assert not calls

                confirmation.value = review.confirmation_token
                app.action_execute()
                if phase == "completed":
                    assert str(status.render()).splitlines() == [
                        "USB write and readback were verified. "
                        "The final operation report is unavailable.",
                        f"Operation ID: {operation_id}",
                        "Reopen Favorites for a fresh read before reviewing another write.",
                    ]
                    assert confirmation.value == ""
                    with pytest.raises(FavoritesEditorError, match="Reopen Favorites"):
                        session.review()
                    confirmation.value = review.confirmation_token
                    app.action_execute()
                    assert "Reopen Favorites" in str(status.render())
                elif phase:
                    assert str(status.render()).splitlines() == [
                        "Execution rejected or failed: Recovery could not be verified.",
                        f"Operation ID: {operation_id}",
                        f"Last verified phase: {phase}",
                    ]
                else:
                    assert str(status.render()).splitlines() == [
                        f"Execution rejected or failed: {generic_error}",
                        f"Operation ID: {operation_id}",
                        "Operation report: unavailable",
                        "Recovery: unavailable",
                    ]
                assert calls == [review.plan]
                if phase != "completed":
                    assert session.review() == review
                    assert confirmation.value == review.confirmation_token

        asyncio.run(exercise())

    monkeypatch.setattr(favorites_editor, "open_favorites_usb_editor", open_fixture)
    monkeypatch.setattr(favorites_editor, "execute_favorites_usb_write", reject_execution)
    monkeypatch.setattr(favorites_editor_tui, "run_favorites_editor", launch)
    assert cli.main(
        ["favorites", "edit", "--usb", str(target), "--usb-host-state", str(host_state)],
        environ={"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config")},
    ) == 0
    assert (favorites / document.filename).read_bytes() == document.content
    assert not host_state.exists()


@pytest.mark.parametrize("transition", ["replacement", "disconnect", "review-again"])
def test_manual_usb_review_refuses_a_same_path_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transition: str,
) -> None:
    baseline = _ReadOnlyTestStorage(tmp_path).read_snapshot()
    mountinfo, dev_block, mount, favorites = _usb_write_fixture(
        tmp_path, catalog=baseline.catalog_bytes,
    )
    document, = baseline.documents
    hpd = favorites / document.filename
    hpd.write_bytes(document.content)
    marker = favorites / "unmanaged.txt"
    marker.write_bytes(b"synthetic marker\n")
    detached = tmp_path / "detached"
    detached_hpd = detached / hpd.relative_to(mount)
    host = tmp_path / "host-state"
    session = favorites_editor.open_favorites_usb_editor(
        mount, host_state_directory=host, mountinfo_path=mountinfo,
        sys_dev_block_directory=dev_block,
    )
    original = session.storage._qualification()
    workflow = usb._execute_usb_write_workflow
    allow_fresh_review = False

    def require_fresh_review(preflight, host_state):
        assert allow_fresh_review, "The old confirmation reached the durable workflow."
        return workflow(preflight, host_state)

    monkeypatch.setattr(usb, "_execute_usb_write_workflow", require_fresh_review)

    async def exercise() -> None:
        nonlocal allow_fresh_review
        app = FavoritesEditorApp(session)
        async with app.run_test(size=(140, 50)):
            app.selected_path = FavoritesNavigationPath((2, 2, 4, 5))
            app.query_one("#edit-name", Input).value = "Renamed after fresh review"
            app.action_rename()
            app.action_review()
            old = session.review()
            confirm = app.query_one("#confirmation", Input)
            status = app.query_one("#status", Static)
            assert "Exact plan reviewed" in str(status.render())

            mount.rename(detached)
            mountinfo.write_text("", encoding="utf-8")
            if transition == "disconnect":
                confirm.value = old.confirmation_token
                app.action_execute()
                assert "target_unavailable" in str(status.render())
                assert confirm.value == "" and not host.exists()

            copytree(detached, mount)
            record = original.mount
            _write_mountinfo(
                mountinfo, mount_id=record.mount_id + 1, mount_directory=mount,
                device_major=record.device_major, device_minor=record.device_minor,
            )
            link = dev_block / f"{record.device_major}:{record.device_minor}"
            usb_device = link.resolve().parents[2].with_name("9-2")
            partition = usb_device / "block" / "sdy" / "sdy1"
            partition.mkdir(parents=True)
            _symlink_or_skip(usb_device / "subsystem", dev_block.parents[1] / "bus" / "usb")
            link.unlink()
            _symlink_or_skip(link, partition)
            replacement = session.storage._qualification()
            assert replacement.mount != original.mount
            assert replacement.block_device != original.block_device
            assert replacement.snapshot == original.snapshot

            if transition == "review-again":
                app.action_review()
                assert "Exact plan reviewed" in str(status.render())
                assert session.review().confirmation_token != old.confirmation_token

            confirm.value = old.confirmation_token
            app.action_execute()
            assert (
                "target_stale" if transition == "replacement" else "confirmation is stale"
            ) in str(status.render())
            assert not host.exists()
            assert hpd.read_bytes() == detached_hpd.read_bytes() == document.content

            app.action_review()
            fresh = session.review()
            assert fresh.plan == old.plan and fresh.confirmation_token != old.confirmation_token
            confirm.value = old.confirmation_token
            app.action_execute()
            assert "confirmation is stale" in str(status.render())
            assert not host.exists()

            allow_fresh_review = True
            confirm.value = fresh.confirmation_token
            app.action_execute()
            assert "Fresh reload: exact intended snapshot verified" in str(status.render())
            assert confirm.value == "" and not session.has_changes
            assert session.baseline_snapshot == fresh.plan.intended_snapshot
            assert hpd.read_bytes() == fresh.plan.intended_snapshot.documents[0].content
            operation, = (host / "operations").iterdir()
            assert (operation / "backup" / hpd.name).read_bytes() == document.content
            assert (operation / "report.json").is_file()
            assert detached_hpd.read_bytes() == document.content
            assert (favorites / "f_list.cfg").read_bytes() == baseline.catalog_bytes
            assert marker.read_bytes() == b"synthetic marker\n"

    asyncio.run(exercise())


@pytest.mark.parametrize("reload_outcome", ["exception", "mismatch"])
def test_tui_completed_usb_reload_failure_clears_confirmation_and_blocks_retry(
    tmp_path: Path,
    reload_outcome: str,
) -> None:
    async def exercise() -> None:
        storage = _CompletedUsbReloadStorage(
            tmp_path.resolve(),
            _ReadOnlyTestStorage(tmp_path.resolve()).read_snapshot(),
            reload_outcome,
        )
        session = FavoritesEditorSession.open(storage)
        app = FavoritesEditorApp(session)

        async with app.run_test(size=(140, 50)):
            app.selected_path = FavoritesNavigationPath((2, 2, 4, 5))
            app.query_one("#edit-name", Input).value = "Completed USB reload failure"
            app.action_rename()
            review = session.review()
            confirmation = app.query_one("#confirmation", Input)
            status = app.query_one("#status", Static)

            confirmation.value = review.confirmation_token
            app.action_execute()

            assert confirmation.value == ""
            assert "Favorites write completed" in str(status.render())
            assert "Reopen Favorites" in str(status.render())
            assert storage.executed_plans == [review.plan]

            confirmation.value = review.confirmation_token
            app.action_execute()

            assert confirmation.value == ""
            assert "Reopen Favorites" in str(status.render())
            assert storage.executed_plans == [review.plan]

    asyncio.run(exercise())


@pytest.mark.parametrize(
    ("phase", "valid_id", "expected_lines"),
    [
        (
            "mutation_started", True,
            [f"Operation ID: {'f' * 64}", "Last verified phase: mutation_started"],
        ),
        ("/private/unsupported-phase", True, [f"Operation ID: {'f' * 64}"]),
        ("recovered", True, [f"Operation ID: {'f' * 64}"]),
        ("recovery_required", False, []),
    ],
)
def test_manual_usb_recovery_formatter_uses_only_safe_fields(
    monkeypatch: pytest.MonkeyPatch, phase: str, valid_id: bool, expected_lines: list[str],
) -> None:
    error = FavoritesUsbWriteExecutionError(
        "private exception details",
        operation_id="f" * 64,
        report_path=None,
        recovery_status="unverified",
        rollback_manifest_path=Path("/private/rollback.json"),
        last_verified_rollback_phase=phase,
    )
    if not valid_id:
        error.operation_id = "/private/invalid-id"

    def unexpected_lookup(*args: object, **kwargs: object) -> None:
        pytest.fail("Formatting unverified USB recovery should use only the error fields")

    with monkeypatch.context() as isolated:
        for method in ("open", "resolve", "stat"):
            isolated.setattr(Path, method, unexpected_lookup)
        status = FavoritesEditorApp._execution_error_text(error)
    assert status.splitlines() == [
        "Execution rejected or failed: Recovery could not be verified.",
        *expected_lines,
    ]


def test_tui_external_refresh_is_explicit_and_renders_complete_preview(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        session, _storage, source, factory, controller = _controller(
            tmp_path,
            (_observation(),),
        )
        app = FavoritesEditorApp(session, controller)

        async with app.run_test(size=(160, 60)) as pilot:
            assert factory.calls == 0
            assert source.calls == 0
            button = app.query_one("#external-refresh", Button)
            assert not button.disabled

            app.action_external_refresh()
            for _attempt in range(20):
                await asyncio.sleep(0.01)
                await pilot.pause()
                if source.calls == 1 and not button.disabled:
                    break

            rendered = str(app.query_one("#external-preview", Static).render())
            assert source.calls == 1
            assert "RadioReference preview: succeeded" in rendered
            assert "radioreference / county-49-fire" in rendered
            assert "added=1" in rendered
            assert "external=frequency-100" in rendered
            assert "Fire Dispatch" in rendered

    asyncio.run(exercise())


def test_tui_edit_invalidates_preview_and_disables_refresh(tmp_path: Path) -> None:
    async def exercise() -> None:
        session, _storage, source, _factory, controller = _controller(
            tmp_path,
            (_observation(),),
        )
        app = FavoritesEditorApp(session, controller)

        async with app.run_test(size=(160, 60)) as pilot:
            app.action_external_refresh()
            for _attempt in range(20):
                await asyncio.sleep(0.01)
                await pilot.pause()
                if source.calls == 1:
                    break
            app.selected_path = FavoritesNavigationPath((2, 2, 4, 5))
            app.query_one("#edit-name", Input).value = "Edited after refresh"
            app.action_rename()
            await pilot.pause()

            rendered = str(app.query_one("#external-preview", Static).render())
            assert "RadioReference preview: stale" in rendered
            assert "Favorites editor state changed" in rendered
            assert app.query_one("#external-refresh", Button).disabled

    asyncio.run(exercise())


def test_tui_assisted_decisions_are_explicit_unexecuted_and_clearable(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        session, storage, source, _factory, controller = _controller(
            tmp_path,
            (_observation(),),
        )
        baseline = storage.value
        app = FavoritesEditorApp(session, controller)

        async with app.run_test(size=(170, 70)) as pilot:
            assert app.query_one("#external-ignore", Button).disabled
            app.action_external_refresh()
            for _attempt in range(30):
                await asyncio.sleep(0.01)
                await pilot.pause()
                if source.calls == 1 and not app.query_one("#external-ignore", Button).disabled:
                    break

            app.query_one("#external-record-index", Input).value = "1"
            app.action_external_ignore()
            await pilot.pause()

            plan = str(app.query_one("#external-plan", Static).render())
            status = str(app.query_one("#status", Static).render())
            assert "Assisted synchronization plan: UNEXECUTED" in plan
            assert "Decisions: 1" in plan
            assert "Unresolved supported decisions: 0" in plan
            assert "Favorites bytes changed: no" in plan
            assert "Provenance changed: no" in plan
            assert "Review the exact assisted plan separately before execution" in status
            assert not session.has_changes
            assert storage.value is baseline
            assert not (tmp_path / "provenance.json").exists()

            app.action_external_clear()
            await pilot.pause()

            cleared = str(app.query_one("#external-plan", Static).render())
            assert "Decisions: 0" in cleared
            assert "Unresolved supported decisions: 1" in cleared
            assert "incomplete_decisions" in cleared
            assert storage.value is baseline

    asyncio.run(exercise())


def test_tui_import_requires_exact_preparation_before_adoption(tmp_path: Path) -> None:
    async def exercise() -> None:
        session, storage, source, _factory, controller = _controller(
            tmp_path,
            (_import_observation(),),
        )
        baseline = storage.value
        app = FavoritesEditorApp(session, controller)

        async with app.run_test(size=(180, 80)) as pilot:
            app.action_external_refresh()
            for _attempt in range(30):
                await asyncio.sleep(0.01)
                await pilot.pause()
                if (
                    source.calls == 1
                    and not app.query_one("#external-import-prepare", Button).disabled
                ):
                    break

            app.selected_path = FavoritesNavigationPath((2, 2, 4, 5))
            app.query_one("#external-record-index", Input).value = "1"
            app.action_external_import_prepare()
            await pilot.pause()

            prepared = str(app.query_one("#external-import-preview", Static).render())
            plan_before = str(app.query_one("#external-plan", Static).render())
            assert "Prepared import: NOT ADOPTED" in prepared
            assert "Provider record: frequency-100" in prepared
            assert "Insertion anchor: f_000001.hpd:5" in prepared
            assert "Derived target: f_000001.hpd:6" in prepared
            assert "Template command: C-Freq" in prepared
            assert "name@2=external" in prepared
            assert "frequency@4=external" in prepared
            assert "Resulting raw record: b'C-Freq" in prepared
            assert "Decisions: 0" in plan_before
            assert not app.query_one("#external-import-adopt", Button).disabled
            assert storage.value is baseline
            assert not (tmp_path / "provenance.json").exists()

            app.action_external_import_adopt()
            await pilot.pause()

            adopted = str(app.query_one("#external-plan", Static).render())
            preparation = str(app.query_one("#external-import-preview", Static).render())
            assert "Decisions: 1" in adopted
            assert "Unresolved supported decisions: 0" in adopted
            assert "Favorites bytes changed: yes" in adopted
            assert "Prepared import: none pending" in preparation
            assert "moves into the aggregate decision count" in preparation
            assert "cleared to prevent duplicate adoption" in str(
                app.query_one("#status", Static).render()
            )
            assert storage.value is baseline
            assert not session.has_changes
            assert not (tmp_path / "provenance.json").exists()
            assert source.calls == 1

    asyncio.run(exercise())


def test_tui_assisted_review_and_execution_are_separate_and_single_use(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        session, controller, plan, storage, factory = _controller_plan(tmp_path)
        app = FavoritesEditorApp(session, controller)

        async with app.run_test(size=(180, 80)) as pilot:
            app._external_decisions = plan.decisions
            app._external_plan = plan
            app._refresh_external_preview()

            app.action_external_review()
            await pilot.pause()
            status = str(app.query_one("#status", Static).render())
            assert "Exact assisted plan reviewed" in status
            assert f"Target: {storage.requested_path}" in status
            assert "Confirmation token:" in status
            token = controller.review_external_execution(plan).confirmation_token
            assert app.query_one("#external-confirmation", Input).value == ""

            app.query_one("#external-confirmation", Input).value = token
            app.action_external_execute()
            for _attempt in range(100):
                await asyncio.sleep(0.01)
                await pilot.pause()
                if app._external_execution_thread is None:
                    break

            status = str(app.query_one("#status", Static).render())
            assisted_plan = str(app.query_one("#external-plan", Static).render())
            assert "Assisted execution: completed" in status
            assert "Fresh Favorites and provenance readback" in status
            assert "Assisted synchronization plan: unavailable" in assisted_plan
            assert session.baseline_snapshot == storage.value
            assert controller.planning_context() is None
            assert factory.source.calls == 1

    asyncio.run(exercise())


def test_tui_failed_assisted_confirmation_consumes_and_clears_plan(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        _session, controller, plan, storage, factory = _controller_plan(tmp_path)
        app = FavoritesEditorApp(_session, controller)

        async with app.run_test(size=(180, 80)) as pilot:
            app._external_decisions = plan.decisions
            app._external_plan = plan
            app._refresh_external_preview()
            app.query_one("#external-confirmation", Input).value = "0" * 64
            app.action_external_execute()
            for _attempt in range(100):
                await asyncio.sleep(0.01)
                await pilot.pause()
                if app._external_execution_thread is None:
                    break

            status = str(app.query_one("#status", Static).render())
            assisted_plan = str(app.query_one("#external-plan", Static).render())
            assert "Assisted execution rejected or failed" in status
            assert "Recovery: not_required" in status
            assert "Assisted synchronization plan: unavailable" in assisted_plan
            assert controller.planning_context() is None
            assert storage.execution_plans == []
            assert factory.source.calls == 1

    asyncio.run(exercise())
