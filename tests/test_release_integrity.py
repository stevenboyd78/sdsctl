from __future__ import annotations

import re
import tomllib
from pathlib import Path

from sds200 import __version__

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIRECTORY = ROOT / ".github" / "workflows"
PYTHON_BASE_DIGEST = "08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e"
APPROVED_ACTIONS = {
    "actions/checkout": (
        "3d3c42e5aac5ba805825da76410c181273ba90b1",
        "actions/checkout v7.0.1",
    ),
    "actions/setup-python": (
        "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
        "actions/setup-python v7.1.0",
    ),
    "actions/setup-node": (
        "949feb2413d6458794dcd2491c4babbbce0c15c1",
        "actions/setup-node v7.1.0",
    ),
    "actions/upload-artifact": (
        "cf430e030ddbb5b0abf93d22962f4752f3646cd9",
        "actions/upload-artifact v7.0.2",
    ),
    "actions/download-artifact": (
        "9000827ccba6bdab643e8b6fd33ac0654aef8333",
        "actions/download-artifact v8.0.2",
    ),
    "pypa/gh-action-pypi-publish": (
        "7245906fb61fa33a13554f9d5fb856fe61758086",
        "pypa/gh-action-pypi-publish v1.14.3",
    ),
    "home-assistant/builder/actions/prepare-multi-arch-matrix": (
        "7412f0023ea9b6e58e8bb5059f1660f51376f49a",
        "home-assistant/builder 2026.09.0",
    ),
    "home-assistant/builder/actions/build-image": (
        "7412f0023ea9b6e58e8bb5059f1660f51376f49a",
        "home-assistant/builder 2026.09.0",
    ),
    "home-assistant/builder/actions/publish-multi-arch-manifest": (
        "7412f0023ea9b6e58e8bb5059f1660f51376f49a",
        "home-assistant/builder 2026.09.0",
    ),
    "docker/setup-qemu-action": (
        "99012661954931238ded8c8b007157a8430204e1",
        "docker/setup-qemu-action v4.4.0",
    ),
    "docker/setup-buildx-action": (
        "f87e5991a6d7451dcb8d9637bfbc97413f497069",
        "docker/setup-buildx-action v4.4.1",
    ),
    "docker/login-action": (
        "8aa5831fb8d48d8f76594c7ddde61ae58019f550",
        "docker/login-action v4.8.0",
    ),
    "docker/build-push-action": (
        "c3c9e263c25d99ce0380d002d59b67737d91b0dc",
        "docker/build-push-action v7.4.0",
    ),
}


def _read(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def _workflow_job(workflow: str, job_id: str) -> str:
    jobs = workflow.split("\njobs:\n", 1)[1]
    match = re.search(
        rf"^  {re.escape(job_id)}:[ \t]*\n(.*?)(?=^(?:  )?[\w-]+:|\Z)",
        jobs,
        flags=re.MULTILINE | re.DOTALL,
    )
    assert match is not None, job_id
    return match.group(1)


def _workflow_job_python_version(workflow: str, job_id: str) -> str:
    job = _workflow_job(workflow, job_id)
    steps = re.split(r"^      - ", job, flags=re.MULTILINE)[1:]
    setup_steps = [
        step
        for step in steps
        if re.search(r"^(?:        )?uses: actions/setup-python@", step, re.MULTILINE)
    ]
    assert len(setup_steps) == 1, job_id
    version = re.search(
        r"^        with:[ \t]*\n(?:^ {10}[^\n]*\n)*?^ {10}python-version: ([^\n]+)$",
        setup_steps[0],
        flags=re.MULTILINE,
    )
    assert version is not None, job_id
    return version.group(1)


def _workflow_executables(contents: str) -> tuple[str, ...]:
    """Collect executable run lines and action references, excluding comments."""

    lines = contents.splitlines()
    executables: list[str] = []
    for index, line in enumerate(lines):
        uses_match = re.match(r"^\s*-?\s*uses:\s+([^#\s]+)", line)
        if uses_match is not None:
            executables.append(uses_match.group(1))

        run_match = re.match(r"^(\s*)-?\s*run:\s*(.*?)\s*$", line)
        if run_match is None:
            continue
        indentation, value = run_match.groups()
        if value not in {"|", "|-", ">", ">-"}:
            if value and not value.startswith("#"):
                executables.append(value)
            continue

        run_indentation = len(indentation)
        for command_line in lines[index + 1 :]:
            stripped = command_line.strip()
            if stripped and len(command_line) - len(command_line.lstrip()) <= run_indentation:
                break
            if stripped and not stripped.startswith("#"):
                executables.append(stripped)
    return tuple(executables)


def _single_executable_index(executables: tuple[str, ...], command: str) -> int:
    matches = tuple(index for index, observed in enumerate(executables) if observed == command)
    assert len(matches) == 1, (command, matches, executables)
    return matches[0]


def test_current_status_matches_all_release_metadata() -> None:
    project = tomllib.loads(_read("pyproject.toml"))["project"]
    readme_status = (
        _read("README.md").split("## Project status", 1)[1].split("## Acknowledgments", 1)[0]
    )
    status_match = re.search(r"Version `([^`]+)`", readme_status)
    app_match = re.search(
        r'^version: "([^"\n]+)"$',
        _read("home-assistant/sds200/config.yaml"),
        flags=re.MULTILINE,
    )

    assert status_match is not None
    assert app_match is not None
    assert status_match.group(1) == project["version"] == __version__
    assert app_match.group(1) in {__version__, f"{__version__}-dev"}


def test_python_315_public_support_surfaces_remain_synchronized() -> None:
    project = tomllib.loads(_read("pyproject.toml"))["project"]
    classifiers = project["classifiers"]
    readme = _read("README.md")
    ci = _read(".github/workflows/ci.yml")
    release = _read(".github/workflows/release.yml")
    supported_versions = '["3.11", "3.12", "3.13", "3.14", "3.15"]'

    assert "Programming Language :: Python :: 3.15" in classifiers
    assert "![Python 3.11–3.15]" in readme
    assert "python-3.11--3.15-blue" in readme
    for job_id in ("test", "browser-namespace"):
        matrix = re.search(
            r"^    strategy:[ \t]*\n(?:^ {6}[^\n]*\n)*?"
            r"^      matrix:[ \t]*\n(?:^ {8}[^\n]*\n)*?^ {8}python-version: ([^\n]+)$",
            _workflow_job(ci, job_id),
            flags=re.MULTILINE,
        )
        assert matrix is not None and matrix.group(1) == supported_versions, job_id
        assert _workflow_job_python_version(ci, job_id) == "${{ matrix.python-version }}", job_id
    for job_id in ("package", "favorites-browser"):
        assert _workflow_job_python_version(ci, job_id) == '"3.15"', job_id
    assert _workflow_job_python_version(release, "build") == '"3.15"'


def test_every_external_workflow_action_uses_a_reviewed_immutable_commit() -> None:
    workflow_paths = sorted(WORKFLOW_DIRECTORY.glob("*.yml")) + sorted(
        WORKFLOW_DIRECTORY.glob("*.yaml")
    )
    observed: set[str] = set()

    for path in workflow_paths:
        lines = path.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            uses_match = re.match(r"^\s*-?\s*uses:\s+(.+?)\s*$", line)
            if uses_match is None:
                continue
            reference = uses_match.group(1)
            if reference.startswith("./"):
                continue

            match = re.fullmatch(r"([^@\s#]+)@([^\s#]+)", reference)
            assert match is not None, (
                f"unsupported external action reference in {path}: {reference}"
            )

            action, commit = match.groups()
            assert action in APPROVED_ACTIONS, f"unreviewed action in {path}: {action}"
            expected_commit, expected_comment = APPROVED_ACTIONS[action]
            assert re.fullmatch(r"[0-9a-f]{40}", commit), (path, action, commit)
            assert commit == expected_commit, (path, action, commit)
            assert index > 0 and lines[index - 1].strip() == f"# {expected_comment}"
            observed.add(action)

    assert observed == set(APPROVED_ACTIONS)


def test_container_bases_share_one_reviewed_multi_architecture_digest() -> None:
    pinned_base = f"FROM python:3.15-slim@sha256:{PYTHON_BASE_DIGEST}"
    expected = [f"{pinned_base} AS build", pinned_base]

    for relative_path in ("Dockerfile", "home-assistant/sds200/Dockerfile"):
        dockerfile = _read(relative_path)
        from_lines = [line for line in dockerfile.splitlines() if line.startswith("FROM ")]
        assert from_lines == expected, relative_path


def test_dependabot_retains_python_actions_and_both_docker_roots() -> None:
    dependabot = _read(".github/dependabot.yml")
    updates = re.findall(
        r"^  - package-ecosystem: ([^\n]+)\n"
        r'^    directory: "([^"\n]+)"\n'
        r"^    schedule:\n"
        r"^      interval: ([^\n]+)$",
        dependabot,
        flags=re.MULTILINE,
    )

    assert updates == [
        ("pip", "/", "monthly"),
        ("github-actions", "/", "monthly"),
        ("docker", "/", "monthly"),
        ("docker", "/home-assistant/sds200", "monthly"),
    ]
    assert dependabot.count("  - package-ecosystem:") == len(updates)
    assert (
        "    groups:\n"
        "      monthly-github-actions:\n"
        "        applies-to: version-updates\n"
        "        patterns:\n"
        '          - "*"\n' in dependabot
    )
    assert dependabot.count("      monthly-github-actions:") == 1


def test_ci_and_release_workflows_share_the_measured_coverage_floor() -> None:
    project = tomllib.loads(_read("pyproject.toml"))
    coverage_command = "pytest --cov=sds200 --cov-report=term-missing"
    gallery_command = "python scripts/generate_web_dashboard_screenshots.py --verify-gallery"
    audit_command = (
        "node scripts/audit_web_dashboard_browser.mjs "
        "--startup-timeout-ms 90000 --timeout-ms 30000"
    )
    repeatability_command = (
        "python scripts/generate_web_dashboard_screenshots.py --verify-repeatability "
        "--only theme-system-1920x1080.png "
        "--only theme-system-waterfall-1920x1080.png "
        "--only theme-pip-boy-inspired-waterfall-800x480.png"
    )
    ci_repeatability_command = (
        "python scripts/generate_web_dashboard_screenshots.py --verify-repeatability "
        '--repeatability-evidence-dir "$RUNNER_TEMP/same-chrome-repeatability" '
        "--only theme-system-1920x1080.png "
        "--only theme-system-waterfall-1920x1080.png "
        "--only theme-pip-boy-inspired-waterfall-800x480.png"
    )
    build_command = "python -m build"
    sdist_gallery_command = (
        "python scripts/generate_web_dashboard_screenshots.py --verify-sdist dist"
    )
    twine_command = "python -m twine check dist/*"

    assert project["tool"]["coverage"]["report"]["fail_under"] == 86
    for workflow in (".github/workflows/ci.yml", ".github/workflows/release.yml"):
        executables = _workflow_executables(_read(workflow))
        assert coverage_command in executables
        expected_audit_command = (
            f"{audit_command} --matrix-workers 2"
            if workflow == ".github/workflows/ci.yml"
            else audit_command
        )
        expected_repeatability_command = (
            ci_repeatability_command
            if workflow == ".github/workflows/ci.yml"
            else repeatability_command
        )
        ordered_commands = (
            gallery_command,
            expected_audit_command,
            expected_repeatability_command,
            build_command,
            sdist_gallery_command,
            twine_command,
        )
        ordered_indices = tuple(
            _single_executable_index(executables, command) for command in ordered_commands
        )
        assert ordered_indices == tuple(sorted(ordered_indices)), (workflow, ordered_indices)

    release_executables = _workflow_executables(_read(".github/workflows/release.yml"))
    upload_action = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
    assert _single_executable_index(release_executables, twine_command) < (
        _single_executable_index(release_executables, upload_action)
    )
    assert 'python-version: "3.15"' in _read(".github/workflows/release.yml")

    releasing = _read("docs/releasing.md")
    normalized_releasing = " ".join(releasing.replace("\\\n", " ").split())
    assert gallery_command in releasing
    assert audit_command in releasing
    assert repeatability_command in normalized_releasing
    assert sdist_gallery_command in releasing


def test_ci_shared_browser_decision_only_gates_dashboard_and_mimic_audits() -> None:
    ci = _read(".github/workflows/ci.yml")
    release = _read(".github/workflows/release.yml")
    condition = "if: needs.classify.outputs.shared_browser_audits == 'true'"

    for step in ("Real-Chrome dashboard acceptance", "Real-Chrome Mimic card acceptance"):
        assert f"- name: {step}\n        {condition}\n" in ci

    assert ci.count(condition) == 2
    assert condition not in release


def test_ci_uploads_only_retained_same_chrome_mismatch_evidence() -> None:
    ci = _read(".github/workflows/ci.yml")
    release = _read(".github/workflows/release.yml")
    detect = ci.split("- name: Detect Same-Chrome mismatch evidence", 1)[1].split(
        "- name: Upload Same-Chrome mismatch evidence", 1
    )[0]
    upload = ci.split("- name: Upload Same-Chrome mismatch evidence", 1)[1].split(
        "- name: Build distributions", 1
    )[0]

    assert "id: same_chrome_repeatability" in ci
    assert '--repeatability-evidence-dir "$RUNNER_TEMP/same-chrome-repeatability"' in ci
    assert "steps.same_chrome_repeatability.outcome == 'failure'" in detect
    assert 'test -f "$RUNNER_TEMP/same-chrome-repeatability/report.json"' in detect
    for contract in (
        "failure()",
        "steps.same_chrome_repeatability.outcome == 'failure'",
        "steps.same_chrome_evidence.outcome == 'success'",
        "steps.same_chrome_evidence.outputs.available == 'true'",
        "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
        "path: ${{ runner.temp }}/same-chrome-repeatability/",
        "if-no-files-found: error",
        "retention-days: 30",
        "compression-level: 0",
    ):
        assert contract in upload
    assert "--repeatability-evidence-dir" not in release
    assert "same_chrome_evidence" not in release


def test_workflow_execution_parser_ignores_comments_and_labels() -> None:
    contents = """\
steps:
  # run: python fake-comment.py
  - name: python fake-label.py
    run: |
      # python fake-block-comment.py
      python real-block.py
  - run: python real-inline.py
  # uses: fake/comment@123
  - uses: actions/example@123
"""

    assert _workflow_executables(contents) == (
        "python real-block.py",
        "python real-inline.py",
        "actions/example@123",
    )
