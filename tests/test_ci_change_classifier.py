from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts.classify_ci_changes import (
    ZERO_SHA,
    classify_paths,
    decide_scope,
    is_documentation_path,
    is_favorites_path,
    main,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "docs/web-dashboard.md",
        "docs/assets/dashboard preview.png",
        "docs/theme-font-sources.json",
        "wiki/Home.md",
        ".github/PULL_REQUEST_TEMPLATE.md",
    ],
)
def test_documentation_surfaces_are_recognized(path: str) -> None:
    assert is_documentation_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "src/sds200/web.py",
        "tests/test_web_server.py",
        "scripts/check_docs.py",
        ".github/workflows/ci.yml",
        "pyproject.toml",
        "../README.md",
        "/tmp/README.md",
    ],
)
def test_every_other_surface_remains_full_suite(path: str) -> None:
    assert not is_documentation_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "src/sds200/favorites_editor.py",
        "src/sds200/favorites_profile_preview_http.py",
        "src/sds200/scanner_display_profile_favorites.py",
        "src/sds200/web_assets/favorites-workspace.html",
        "src/sds200/web_assets/favorites-appearance.js",
        "tests/test_favorites_editor.py",
        "tests/test_favorites_profile_preview_http.py",
        "tests/test_scanner_display_profile_favorites.py",
        "tests/fixtures/favorites/synthetic-favorites.hpd",
        "docs/favorites-web-workspace.md",
    ],
)
def test_favorites_surfaces_are_recognized(path: str) -> None:
    assert is_favorites_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "src/sds200/web_auth.py",
        "src/sds200/web_dashboard.py",
        "src/sds200/browser_device_http.py",
        "src/sds200/favorites.py",
        "src/sds200/web_assets/dashboard.js",
        "tests/test_web_auth.py",
        "scripts/favorites_helper.py",
        ".github/workflows/ci.yml",
        "pyproject.toml",
        "../src/sds200/favorites_editor.py",
        "/tmp/favorites_editor.py",
    ],
)
def test_shared_unknown_and_malformed_paths_are_not_favorites_scoped(path: str) -> None:
    assert not is_favorites_path(path)


def test_only_documentation_paths_select_the_bounded_scope() -> None:
    decision = classify_paths(["README.md", "docs/web-dashboard.md", "README.md", "CHANGELOG.md"])

    assert not decision.full_suite
    assert decision.scope == "documentation"
    assert not decision.shared_browser_audits
    assert decision.changed_paths == ("CHANGELOG.md", "README.md", "docs/web-dashboard.md")


def test_only_favorites_paths_select_the_component_scope() -> None:
    decision = classify_paths(
        [
            "src/sds200/favorites_editor.py",
            "src/sds200/scanner_display_profile_favorites.py",
            "src/sds200/web_assets/favorites-workspace.html",
            "tests/test_favorites_editor.py",
            "docs/favorites-web-workspace.md",
        ]
    )

    assert not decision.full_suite
    assert decision.scope == "favorites-web"
    assert decision.shared_browser_audits
    assert decision.changed_paths == (
        "docs/favorites-web-workspace.md",
        "src/sds200/favorites_editor.py",
        "src/sds200/scanner_display_profile_favorites.py",
        "src/sds200/web_assets/favorites-workspace.html",
        "tests/test_favorites_editor.py",
    )


@pytest.mark.parametrize(
    "name",
    [
        "favorites-appearance.js",
        "favorites-profiles.js",
        "favorites-workspace.css",
        "favorites-workspace.html",
    ],
)
def test_editor_assets_keep_favorites_ci_without_shared_browser_audits(name: str) -> None:
    decision = classify_paths([f"src/sds200/web_assets/{name}", "CHANGELOG.md"])

    assert decision.scope == "favorites-web"
    assert not decision.full_suite
    assert not decision.shared_browser_audits


@pytest.mark.parametrize(
    "path",
    [
        "src/sds200/favorites_storage_local.py",
        "src/sds200/favorites_storage_usb.py",
        "src/sds200/scanner_display_profile_favorites.py",
        "src/sds200/web_assets/favorites-future.js",
        "tests/test_favorites_web_assets.py",
        "tests/fixtures/favorites/example.txt",
        "docs/favorites-web-workspace.md",
    ],
)
def test_mixed_editor_and_other_favorites_paths_keep_shared_browser_audits(path: str) -> None:
    decision = classify_paths(["src/sds200/web_assets/favorites-profiles.js", path])

    assert decision.scope == "favorites-web"
    assert not decision.full_suite
    assert decision.shared_browser_audits


def test_favorites_preview_and_release_note_select_the_component_scope() -> None:
    paths = [
        "CHANGELOG.md",
        "docs/favorites-web-workspace.md",
        "src/sds200/web_assets/favorites-profiles.js",
        "tests/test_favorites_web_assets.py",
    ]

    decision = classify_paths(paths)

    assert not decision.full_suite
    assert decision.scope == "favorites-web"
    assert decision.shared_browser_audits
    assert decision.changed_paths == tuple(sorted(paths))


@pytest.mark.parametrize(
    "shared_path",
    [
        "src/sds200/web_dashboard.py",
        "tests/test_web_auth.py",
        ".github/workflows/ci.yml",
        "scripts/classify_ci_changes.py",
        "pyproject.toml",
        "README.md",
        "docs/CHANGELOG.md",
        "changelog.md",
    ],
)
def test_changelog_does_not_reduce_ci_for_shared_or_unknown_changes(
    shared_path: str,
) -> None:
    decision = classify_paths(["src/sds200/favorites_editor.py", "CHANGELOG.md", shared_path])

    assert decision.full_suite
    assert decision.scope == "full"
    assert decision.shared_browser_audits


@pytest.mark.parametrize(
    "paths",
    [
        [],
        ["src/sds200/web.py"],
        ["docs/web-dashboard.md", "tests/test_web_server.py"],
        ["docs/web-dashboard.md", ".github/workflows/ci.yml"],
        ["src/sds200/favorites_editor.py", "src/sds200/web_auth.py"],
        ["src/sds200/favorites_editor.py", "README.md"],
    ],
)
def test_empty_unknown_and_mixed_changes_fail_closed(paths: list[str]) -> None:
    decision = classify_paths(paths)

    assert decision.full_suite
    assert decision.scope == "full"
    assert decision.shared_browser_audits


def test_untrusted_path_text_is_not_copied_into_workflow_output_reason() -> None:
    decision = classify_paths(["src/name\nfull_suite=false.py"])

    assert decision.full_suite
    assert "\n" not in decision.reason
    assert "full_suite" not in decision.reason


@pytest.mark.parametrize("event", ["workflow_dispatch", "schedule", "", "pull_request_target"])
def test_non_diff_events_require_full_ci(tmp_path: Path, event: str) -> None:
    decision = decide_scope(event=event, base="base", head="head", repo=tmp_path)

    assert decision.full_suite
    assert decision.changed_paths == ()


@pytest.mark.parametrize(
    ("base", "head"),
    [("", "head"), ("base", ""), (ZERO_SHA, "head")],
)
def test_missing_or_unusable_revisions_require_full_ci(
    tmp_path: Path, base: str, head: str
) -> None:
    decision = decide_scope(event="push", base=base, head=head, repo=tmp_path)

    assert decision.full_suite
    assert decision.changed_paths == ()


def test_unresolvable_revisions_require_full_ci(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")

    decision = decide_scope(
        event="pull_request",
        base="missing-base",
        head="missing-head",
        repo=repo,
    )

    assert decision.full_suite
    assert decision.scope == "full"
    assert decision.shared_browser_audits
    assert decision.reason == "changed paths could not be determined safely"
    assert decision.changed_paths == ()


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ("git", "-C", str(repo), *args),
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


@pytest.fixture
def diverged_repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "CI classifier test")
    _git(repo, "config", "user.email", "ci-classifier@example.invalid")
    _git(repo, "commit", "--allow-empty", "-m", "common ancestor")
    common = _git(repo, "rev-parse", "HEAD")
    for path in ("src/sds200/remote_audio.py", "tests/test_remote_audio.py"):
        file = repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("value = 1\n", encoding="utf-8")
    _git(repo, "add", "--all")
    _git(repo, "commit", "-m", "main-only audio changes")
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "switch", "--detach", common)
    return repo, base, common


@pytest.mark.parametrize(
    ("topic_paths", "expected_scope", "shared_audits"),
    [
        (
            ("src/sds200/web_assets/favorites-profiles.js", "tests/test_favorites_web_assets.py"),
            "favorites-web",
            True,
        ),
        (("docs/favorites-web.md",), "documentation", False),
        (("src/sds200/web_auth.py",), "full", True),
        ((".github/workflows/ci.yml",), "full", True),
        ((".github/codeql/codeql-config.yml",), "full", True),
        (("unknown-surface",), "full", True),
    ],
)
def test_stale_pull_request_uses_only_its_own_changed_paths(
    diverged_repo: tuple[Path, str, str],
    topic_paths: tuple[str, ...],
    expected_scope: str,
    shared_audits: bool,
) -> None:
    repo, base, _ = diverged_repo
    for path in topic_paths:
        file = repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("topic change\n", encoding="utf-8")
    _git(repo, "add", "--all")
    _git(repo, "commit", "-m", "topic changes")
    head = _git(repo, "rev-parse", "HEAD")

    pull_request = decide_scope(event="pull_request", base=base, head=head, repo=repo)
    push = decide_scope(event="push", base=base, head=head, repo=repo)

    assert pull_request.scope == expected_scope
    assert pull_request.full_suite is (expected_scope == "full")
    assert pull_request.shared_browser_audits is shared_audits
    assert pull_request.changed_paths == tuple(sorted(topic_paths))
    assert push.full_suite and push.shared_browser_audits
    assert push.changed_paths == tuple(
        sorted((*topic_paths, "src/sds200/remote_audio.py", "tests/test_remote_audio.py"))
    )


@pytest.mark.parametrize("history", ["shallow", "unrelated", "criss-cross"])
def test_unprovable_pull_request_ancestry_requires_full_ci(
    diverged_repo: tuple[Path, str, str], history: str
) -> None:
    repo, base, common = diverged_repo
    document = repo / "README.md"
    document.write_text("# Topic\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "documentation topic")
    topic = _git(repo, "rev-parse", "HEAD")
    tree = _git(repo, "rev-parse", f"{topic}^{{tree}}")
    if history == "shallow":
        # A nonempty shallow boundary can hide ancestry even if Git still finds a base.
        (repo / ".git" / "shallow").write_text(f"{common}\n", encoding="ascii")
        head = topic
    elif history == "unrelated":
        head = _git(repo, "commit-tree", tree, "-m", "unrelated root")
    else:
        base_tree = _git(repo, "rev-parse", f"{base}^{{tree}}")
        head = _git(repo, "commit-tree", tree, "-p", topic, "-p", base, "-m", "topic merge")
        base = _git(repo, "commit-tree", base_tree, "-p", base, "-p", topic, "-m", "base merge")
        assert set(_git(repo, "merge-base", "--all", base, head).splitlines()) == {
            topic,
            _git(repo, "rev-parse", f"{base}^1"),
        }

    decision = decide_scope(event="pull_request", base=base, head=head, repo=repo)

    assert decision.full_suite and decision.shared_browser_audits
    assert decision.scope == "full"
    assert decision.changed_paths == ()


def test_git_diff_keeps_both_sides_of_runtime_to_documentation_rename(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "CI classifier test")
    _git(repo, "config", "user.email", "ci-classifier@example.invalid")
    source = repo / "src" / "runtime.py"
    source.parent.mkdir()
    source.write_text("value = 1\n", encoding="utf-8")
    _git(repo, "add", "src/runtime.py")
    _git(repo, "commit", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")

    target = repo / "docs" / "runtime.md"
    target.parent.mkdir()
    source.rename(target)
    _git(repo, "add", "--all")
    _git(repo, "commit", "-m", "rename")
    head = _git(repo, "rev-parse", "HEAD")

    decision = decide_scope(event="pull_request", base=base, head=head, repo=repo)

    assert decision.full_suite
    assert decision.changed_paths == ("docs/runtime.md", "src/runtime.py")


def test_git_diff_keeps_favorites_to_shared_rename_in_full_scope(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "CI classifier test")
    _git(repo, "config", "user.email", "ci-classifier@example.invalid")
    source = repo / "src" / "sds200" / "favorites_editor.py"
    source.parent.mkdir(parents=True)
    source.write_text("value = 1\n", encoding="utf-8")
    _git(repo, "add", "src/sds200/favorites_editor.py")
    _git(repo, "commit", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")

    target = repo / "src" / "sds200" / "web_dashboard.py"
    source.rename(target)
    _git(repo, "add", "--all")
    _git(repo, "commit", "-m", "cross subsystem boundary")
    head = _git(repo, "rev-parse", "HEAD")

    decision = decide_scope(event="pull_request", base=base, head=head, repo=repo)

    assert decision.full_suite
    assert decision.scope == "full"
    assert decision.shared_browser_audits
    assert decision.changed_paths == (
        "src/sds200/favorites_editor.py",
        "src/sds200/web_dashboard.py",
    )


def test_favorites_and_changelog_pull_request_is_targeted_but_push_is_always_full(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "CI classifier test")
    _git(repo, "config", "user.email", "ci-classifier@example.invalid")
    source = repo / "src" / "sds200" / "favorites_editor.py"
    source.parent.mkdir(parents=True)
    source.write_text("value = 1\n", encoding="utf-8")
    _git(repo, "add", "src/sds200/favorites_editor.py")
    _git(repo, "commit", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    source.write_text("value = 2\n", encoding="utf-8")
    (repo / "CHANGELOG.md").write_text("# Favorites change\n", encoding="utf-8")
    _git(repo, "add", "src/sds200/favorites_editor.py", "CHANGELOG.md")
    _git(repo, "commit", "-m", "favorites")
    head = _git(repo, "rev-parse", "HEAD")

    pull_request = decide_scope(event="pull_request", base=base, head=head, repo=repo)
    push = decide_scope(event="push", base=base, head=head, repo=repo)

    assert not pull_request.full_suite
    assert pull_request.scope == "favorites-web"
    assert push.full_suite
    assert push.shared_browser_audits
    assert push.scope == "full"
    assert push.changed_paths == ("CHANGELOG.md", "src/sds200/favorites_editor.py")


def test_documentation_push_is_always_full(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "CI classifier test")
    _git(repo, "config", "user.email", "ci-classifier@example.invalid")
    document = repo / "docs" / "favorites-web.md"
    document.parent.mkdir()
    document.write_text("# Initial\n", encoding="utf-8")
    _git(repo, "add", "docs/favorites-web.md")
    _git(repo, "commit", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    document.write_text("# Updated\n", encoding="utf-8")
    _git(repo, "add", "docs/favorites-web.md")
    _git(repo, "commit", "-m", "documentation")
    head = _git(repo, "rev-parse", "HEAD")

    pull_request = decide_scope(
        event="pull_request", base=base, head=head, repo=repo
    )
    push = decide_scope(event="push", base=base, head=head, repo=repo)

    assert not pull_request.full_suite
    assert pull_request.scope == "documentation"
    assert push.full_suite
    assert push.shared_browser_audits
    assert push.scope == "full"
    assert push.changed_paths == ("docs/favorites-web.md",)


def test_cli_writes_stable_github_outputs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "github-output"

    assert (
        main(
            [
                "--event",
                "workflow_dispatch",
                "--github-output",
                str(output),
            ]
        )
        == 0
    )

    assert output.read_text(encoding="utf-8").splitlines() == [
        "full_suite=true",
        "scope=full",
        "shared_browser_audits=true",
        "changed_count=0",
        "reason=a non-diff event requires full CI",
    ]
    printed = capsys.readouterr().out
    assert "Full suite: yes" in printed
    assert "Shared browser audits: yes" in printed


def test_ci_workflow_runs_the_classifier_before_any_selective_job() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    classify, ordinary = workflow.split("  test:\n", 1)
    test_job, namespace = ordinary.split("  browser-namespace:\n", 1)
    namespace_job, remaining_jobs = namespace.split("  package:\n", 1)
    package, favorites_audit = remaining_jobs.split("  favorites-browser:\n", 1)

    assert "  classify:\n" in classify
    assert "fetch-depth: 0" in classify
    assert "python scripts/classify_ci_changes.py" in classify
    assert "github.event.pull_request.base.sha || github.event.before" in classify
    assert "github.event.pull_request.head.sha || github.sha" in classify
    assert "Require recognized validation scope" in classify
    assert "shared_browser_audits: ${{ steps.scope.outputs.shared_browser_audits }}" in classify
    assert 'case "$FULL_SUITE:$SCOPE:$SHARED_BROWSER_AUDITS" in' in classify
    for route in (
        "true:full:true",
        "false:documentation:false",
        "false:favorites-web:true",
        "false:favorites-web:false",
    ):
        assert route in classify
    assert "paths-ignore:" not in workflow
    assert "Pytest Favorites subsystem" in test_job
    assert "tests/test_favorites_*.py" in test_job
    assert "tests/test_scanner_display_profile_favorites.py" in test_job
    assert "tests/test_web_auth.py" in test_job
    assert "tests/test_web_dashboard.py" in test_job
    assert "tests/test_browser_device_http.py" in test_job
    assert "needs.classify.outputs.scope == 'favorites-web'" in test_job
    assert (
        "      - name: Precompile test scaffolding\n"
        "        if: needs.classify.outputs.full_suite == 'true'\n"
        "        run: python -I -m compileall -q -l --invalidation-mode checked-hash tests\n\n"
        "      - name: Pytest\n"
    ) in test_job
    assert "Precompile test scaffolding" not in namespace_job + package + favorites_audit
    for selective_job, expected_full_guards in ((test_job, 7), (namespace_job, 8)):
        assert "needs: classify" in selective_job
        pre_runner = selective_job.split("runs-on:", 1)[0]
        assert "if: needs.classify.outputs.full_suite" not in pre_runner
        assert (
            selective_job.count("if: needs.classify.outputs.full_suite == 'true'")
            == expected_full_guards
        )
    assert "Confirm bounded selective scope" in test_job
    assert "if: needs.classify.outputs.full_suite == 'false'" in test_job
    assert "bounded ${{ needs.classify.outputs.scope }} validation scope" in test_job
    assert "Confirm bounded non-namespace scope" in namespace_job
    assert "needs.classify.outputs.scope != 'full'" in namespace_job
    assert "needs: classify" in package
    assert "if: needs.classify.outputs.full_suite" not in package
    assert "audit_favorites_browser.mjs" not in package
    for step in (
        "Real-Chrome dashboard acceptance",
        "Real-Chrome Mimic card acceptance",
        "Same-Chrome screenshot repeatability",
        "Check distributions",
    ):
        assert f"- name: {step}\n" in package
    audit_job = favorites_audit.split("    steps:\n", 1)[0]
    assert "name: Real-Chrome Favorites acceptance" in audit_job
    assert "needs: classify" in audit_job
    assert "runs-on: ubuntu-22.04" in audit_job
    guards = [line.strip() for line in audit_job.splitlines() if line.strip().startswith("if:")]
    assert guards == [
        "if: needs.classify.outputs.scope == 'full' || "
        "needs.classify.outputs.scope == 'favorites-web'"
    ]
    assert "unshare --user --map-current-user --net --keep-caps" in favorites_audit
    assert 'test "$(ip -o link show | wc -l)" -eq 1' in favorites_audit
    assert 'test -z "$(ip route show default)"' in favorites_audit
    assert 'test -z "$(ip -6 route show default)"' in favorites_audit
    assert "node scripts/audit_favorites_browser.mjs" in favorites_audit


def test_checked_out_merge_includes_merge_only_runtime_delta(diverged_repo):
    repo, base, common = diverged_repo
    doc = repo / "README.md"
    doc.write_text("# Topic\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "documentation-only topic")
    head = _git(repo, "rev-parse", "HEAD")
    _git(repo, "switch", "--detach", base)
    _git(repo, "merge", "--no-commit", "--no-ff", head)
    runtime = repo / "src/sds200/remote_audio.py"
    runtime.write_text("value = 2\n", encoding="utf-8")
    _git(repo, "add", "src/sds200/remote_audio.py")
    _git(repo, "commit", "-m", "tested merge with an additional runtime delta")
    merge = _git(repo, "rev-parse", "HEAD")

    tested = decide_scope(event="pull_request", base=base, head=head, repo=repo, tested_merge=merge)
    topic_only = decide_scope(event="pull_request", base=base, head=head, repo=repo)
    assert tested.full_suite and tested.shared_browser_audits
    assert tested.changed_paths == ("README.md", "src/sds200/remote_audio.py")
    assert topic_only.scope == "documentation"
    wrong_checkout = decide_scope(
        event="pull_request", base=base, head=head, repo=repo, tested_merge=head
    )
    reversed_parents = decide_scope(
        event="pull_request", base=head, head=base, repo=repo, tested_merge=merge
    )
    assert wrong_checkout.full_suite and reversed_parents.full_suite

    _git(repo, "switch", "--detach", common)
    wrong_head = decide_scope(
        event="pull_request", base=base, head=head, repo=repo, tested_merge=merge
    )
    assert wrong_head.full_suite
