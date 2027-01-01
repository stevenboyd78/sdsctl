#!/usr/bin/env python3
"""Fail-closed change classifier for the ordinary CI workflow.

Documentation-only changes may omit the expensive Python and browser-namespace
matrices. Pull requests confined to the dedicated Favorites subsystem may use
its focused component and shared-boundary matrix, with an optional root
changelog entry. Only the dedicated editor assets can also omit the shared
Dashboard and Mimic browser audits. Pull requests are compared against their
verified CI checkout, or their unique merge base for local comparisons. Every
push, unknown, mixed, empty, or manually dispatched
scope keeps the complete validation suite.
"""

from __future__ import annotations

import argparse
import os
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ZERO_SHA = "0" * 40
DOCUMENTATION_TREES = frozenset({"docs", "wiki"})
DOCUMENTATION_SUFFIXES = frozenset({".md", ".mdx", ".rst"})
FAVORITES_DOC_PREFIX = "favorites"
FAVORITES_ASSET_SUFFIXES = frozenset({".css", ".html", ".js"})
FAVORITES_EDITOR_ASSETS = frozenset(
    {
        "src/sds200/web_assets/favorites-appearance.js",
        "src/sds200/web_assets/favorites-profiles.js",
        "src/sds200/web_assets/favorites-workspace.css",
        "src/sds200/web_assets/favorites-workspace.html",
    }
)


@dataclass(frozen=True)
class ScopeDecision:
    full_suite: bool
    scope: str
    reason: str
    changed_paths: tuple[str, ...] = ()

    @property
    def shared_browser_audits(self) -> bool:
        """Keep Dashboard and Mimic audits for Favorites beyond the editor assets."""

        if self.scope == "documentation":
            return False
        editor_assets_only = (
            self.scope == "favorites-web"
            and bool(self.changed_paths)
            and all(
                path == "CHANGELOG.md" or path in FAVORITES_EDITOR_ASSETS
                for path in self.changed_paths
            )
        )
        return not editor_assets_only


def is_documentation_path(value: str) -> bool:
    """Return whether *value* is confined to a documentation-only surface."""

    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        return False
    if path.suffix.lower() in DOCUMENTATION_SUFFIXES:
        return True
    return path.parts[0] in DOCUMENTATION_TREES


def is_favorites_path(value: str) -> bool:
    """Return whether *value* is confined to the dedicated Favorites surface."""

    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        return False
    if (
        len(path.parts) == 3
        and path.parts[:2] == ("src", "sds200")
        and path.name.startswith("favorites_")
        and path.suffix == ".py"
    ):
        return True
    if path.as_posix() == "src/sds200/scanner_display_profile_favorites.py":
        return True
    if (
        len(path.parts) == 4
        and path.parts[:3] == ("src", "sds200", "web_assets")
        and path.name.startswith("favorites-")
        and path.suffix in FAVORITES_ASSET_SUFFIXES
    ):
        return True
    if (
        len(path.parts) == 2
        and path.parts[0] == "tests"
        and path.name.startswith("test_favorites_")
        and path.suffix == ".py"
    ):
        return True
    if path.as_posix() == "tests/test_scanner_display_profile_favorites.py":
        return True
    if len(path.parts) >= 3 and path.parts[:3] == ("tests", "fixtures", "favorites"):
        return True
    return (
        len(path.parts) == 2
        and path.parts[0] == "docs"
        and path.name.startswith(FAVORITES_DOC_PREFIX)
        and path.suffix.lower() in DOCUMENTATION_SUFFIXES
    )


def classify_paths(paths: Sequence[str]) -> ScopeDecision:
    """Classify changed paths, defaulting every uncertain scope to full CI."""

    changed_paths = tuple(sorted(set(paths)))
    if not changed_paths:
        return ScopeDecision(True, "full", "no changed paths were available")

    non_documentation = tuple(path for path in changed_paths if not is_documentation_path(path))
    if non_documentation and all(
        path == "CHANGELOG.md" or is_favorites_path(path) for path in changed_paths
    ):
        return ScopeDecision(
            False,
            "favorites-web",
            "changes are confined to Favorites and the optional root changelog",
            changed_paths,
        )
    if non_documentation:
        return ScopeDecision(
            True,
            "full",
            f"{len(non_documentation)} runtime-sensitive or unclassified path(s) changed",
            changed_paths,
        )

    return ScopeDecision(
        False,
        "documentation",
        "all changed paths are confined to documentation surfaces",
        changed_paths,
    )


def changed_paths(repo: Path, base: str, head: str) -> tuple[str, ...]:
    """Return both sides of renames by disabling rename folding in the diff."""

    command = (
        "git",
        "-C",
        str(repo),
        "diff",
        "--name-only",
        "-z",
        "--no-renames",
        base,
        head,
        "--",
    )
    result = subprocess.run(command, check=True, capture_output=True)
    return tuple(os.fsdecode(raw_path) for raw_path in result.stdout.split(b"\0") if raw_path)


def pull_request_merge_base(repo: Path, base: str, head: str) -> str | None:
    """Find the sole common ancestor suitable for a pull request comparison."""

    git = ("git", "-C", str(repo))
    shallow = subprocess.run(
        (*git, "rev-parse", "--is-shallow-repository"), check=True, capture_output=True
    )
    if shallow.stdout.strip() != b"false":
        return None

    result = subprocess.run(
        (*git, "merge-base", "--all", "--", base, head), check=True, capture_output=True
    )
    merge_bases = result.stdout.splitlines()
    if len(merge_bases) != 1:
        return None
    return merge_bases[0].decode("ascii")


def decide_scope(
    *, event: str, base: str, head: str, repo: Path, tested_merge: str | None = None
) -> ScopeDecision:
    """Resolve the event's comparison and return its conservative CI scope."""

    if event not in {"push", "pull_request"}:
        return ScopeDecision(True, "full", "a non-diff event requires full CI")
    if not base or not head:
        return ScopeDecision(True, "full", "base or head revision is unavailable")
    if base == ZERO_SHA:
        return ScopeDecision(True, "full", "the push has no usable before revision")
    try:
        comparison_base = base
        comparison_head = head
        if event == "pull_request" and tested_merge is not None:
            # Compare the tree CI checks out against its first parent. The two
            # topic tips would also include reversed changes from the base.
            graph = subprocess.run(
                ("git", "-C", str(repo), "rev-list", "--parents", "-1", "HEAD"),
                check=True,
                capture_output=True,
                text=True,
            ).stdout.split()
            if graph != [tested_merge, base, head]:
                return ScopeDecision(
                    True, "full", "the checked-out PR merge or its ordered parents differ"
                )
            comparison_head = tested_merge
        elif event == "pull_request":
            merge_base = pull_request_merge_base(repo, base, head)
            if merge_base is None:
                return ScopeDecision(
                    True, "full", "pull request ancestry could not be determined safely"
                )
            comparison_base = merge_base
        paths = changed_paths(repo, comparison_base, comparison_head)
    except (OSError, subprocess.CalledProcessError):
        return ScopeDecision(
            True,
            "full",
            "changed paths could not be determined safely",
        )
    if event == "push":
        return ScopeDecision(
            True,
            "full",
            "every pushed revision requires full CI",
            tuple(sorted(set(paths))),
        )
    return classify_paths(paths)


def write_github_output(path: Path, decision: ScopeDecision) -> None:
    """Append stable scalar outputs for downstream workflow jobs."""

    with path.open("a", encoding="utf-8") as output:
        output.write(f"full_suite={'true' if decision.full_suite else 'false'}\n")
        output.write(f"scope={decision.scope}\n")
        shared_browser_audits = "true" if decision.shared_browser_audits else "false"
        output.write(f"shared_browser_audits={shared_browser_audits}\n")
        output.write(f"changed_count={len(decision.changed_paths)}\n")
        output.write(f"reason={decision.reason}\n")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", required=True)
    parser.add_argument("--base", default="")
    parser.add_argument("--head", default="")
    parser.add_argument("--tested-merge")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--github-output", type=Path)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    decision = decide_scope(
        event=args.event,
        base=args.base,
        head=args.head,
        repo=args.repo,
        tested_merge=args.tested_merge,
    )
    if args.github_output is not None:
        write_github_output(args.github_output, decision)

    print(f"CI scope: {decision.scope}")
    print(f"Full suite: {'yes' if decision.full_suite else 'no'}")
    print(f"Shared browser audits: {'yes' if decision.shared_browser_audits else 'no'}")
    print(f"Reason: {decision.reason}")
    if decision.changed_paths:
        print("Changed paths:")
        for path in decision.changed_paths:
            print(f"- {path!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
