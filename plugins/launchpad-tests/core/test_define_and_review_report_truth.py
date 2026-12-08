"""What /lp-define and /lp-review tell the user matches what happened.

- The infrastructure consent counts executable files from the run instead of
  printing a fixed number (it once said 7 while the overlay held 12).
- /lp-define's brownfield panel reports each gate from disk and never claims
  "all gates green" when the hooks were not installed.
- /lp-review with no `origin/main` reviews the branch against a local default
  branch when HEAD is ahead of it, and says plainly when there is nothing to
  review instead of reporting a clean review of an empty scope.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2] / "launchpad"
COMMANDS = PLUGIN / "commands"
SCRIPTS = PLUGIN / "scripts"


def _read(name: str) -> str:
    return (COMMANDS / name).read_text(encoding="utf-8")


def _section(text: str, start: str, end: str) -> str:
    i = text.index(start)
    return text[i : text.index(end, i + len(start))]


# Consent count


@pytest.mark.parametrize("command", ["lp-define.md", "lp-bootstrap.md"])
def test_consent_prompt_counts_executables_from_the_run(command: str) -> None:
    text = _read(command)
    block = _section(text, "LaunchPad will create N files", "Proceed? [Y/n]")
    assert "including E executable" in block
    assert re.search(r"\d+\s+executable", block) is None
    assert "never from a fixed" in text
    assert "INFRASTRUCTURE_FILES" in text


def test_overlay_marks_executables_by_mode() -> None:
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    import lp_bootstrap

    executables = [row[1] for row in lp_bootstrap.INFRASTRUCTURE_FILES if row[3] & 0o111]
    assert "scripts/compound/loop.sh" in executables
    assert "scripts/hooks/audit-skills.sh" in executables
    assert ".gitignore" not in executables


# Brownfield panel


def test_brownfield_panel_reports_gates_from_disk() -> None:
    text = _read("lp-define.md")
    body = _section(text, "### Brownfield variant", "### Telemetry-disabled modifier")
    assert "all gates green:" not in body
    assert "installed/verified" not in body
    assert "Tier 1 governance after this run:" in body
    assert "not installed" in body
    assert "declined" in body and "the infrastructure prompt" in body


def test_brownfield_panel_finds_the_hooks_folder_through_git(tmp_path: Path) -> None:
    text = _read("lp-define.md")
    body = _section(text, "### Brownfield variant", "### Telemetry-disabled modifier")
    assert ".git/hooks |" not in body
    assert "active in\n    <hooks folder>" in body
    assert "`git rev-parse --git-path hooks`" in body

    def hooks_path() -> str:
        return subprocess.run(
            ["git", "rev-parse", "--git-path", "hooks"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    assert hooks_path() == ".git/hooks"
    subprocess.run(["git", "config", "core.hooksPath", ".githooks"], cwd=tmp_path, check=True)
    assert hooks_path() == ".githooks"


def _hooks_active_check() -> str:
    body = _section(_read("lp-define.md"), "### Brownfield variant", "### Telemetry-disabled modifier")
    block = _section(body, "Decide it with:", "\n```\n")
    return block.split("```bash\n", 1)[1]


@pytest.mark.parametrize(
    ("hook", "mode", "expected"),
    [
        (None, 0, "no"),
        ("#!/bin/sh\nlefthook run pre-commit\n", 0o644, "no"),
        ("#!/bin/sh\nexec other-tool pre-commit\n", 0o755, "no"),
        ("#!/bin/sh\nlefthook run pre-commit\n", 0o755, "yes"),
    ],
    ids=["no-hook", "not-executable", "another-tool", "lefthook"],
)
def test_brownfield_panel_counts_only_an_executable_lefthook_hook_as_active(
    tmp_path: Path, hook: str | None, mode: int, expected: str
) -> None:
    body = _section(_read("lp-define.md"), "### Brownfield variant", "### Telemetry-disabled modifier")
    assert "suggest `/lp-build` only when `HOOKS_ACTIVE=yes`" in body
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "core.hooksPath", ".githooks"], cwd=tmp_path, check=True)
    if hook is not None:
        hooks = tmp_path / ".githooks"
        hooks.mkdir()
        (hooks / "pre-commit").write_text(hook, encoding="utf-8")
        (hooks / "pre-commit").chmod(mode)
    result = subprocess.run(
        ["bash", "-c", _hooks_active_check() + '\nprintf %s "$HOOKS_ACTIVE"'],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == expected


# Review base with no remote


def test_local_base_review_runs_database_detection() -> None:
    text = _read("lp-review.md")
    step_1 = _section(text, "## Step 1: Determine Diff Scope", "### Step 1.A")
    at = step_1.index("db_change_detector.py")
    detector = step_1[at - 400 : at]
    assert "Step 1.A not triggered" not in detector
    assert "local-base mode with `$LOCAL_BASE_REF` in\n  place of `origin/main`" in detector
    case_2 = _section(text, "**Case 2:", "**Both cases share")
    assert "run Step 1 (database detection included)" in case_2


def _detection_snippet() -> str:
    text = _read("lp-review.md")
    start = text.index("HAS_HEAD=$(git rev-parse")
    return text[start : text.index("```", start)]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env=_env())


def _env() -> dict[str, str]:
    return {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@invalid",
    }


def _repo(tmp_path: Path, default: str) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", default)
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-qm", "a")
    return repo


def _local_base(repo: Path) -> str:
    script = _detection_snippet() + '\nprintf "%s" "$LOCAL_BASE"\n'
    result = subprocess.run(
        ["bash", "-c", script], cwd=repo, capture_output=True, text=True, env=_env(), check=True
    )
    return result.stdout


def _branch_with_commit(repo: Path) -> None:
    _git(repo, "switch", "-qc", "feature")
    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-qm", "b")


@pytest.mark.parametrize("default", ["main", "master"])
def test_feature_branch_without_remote_uses_the_local_default(tmp_path: Path, default: str) -> None:
    repo = _repo(tmp_path, default)
    _branch_with_commit(repo)
    assert _local_base(repo) == default


def test_init_default_branch_is_tried_first(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "trunk")
    _git(repo, "config", "init.defaultBranch", "trunk")
    _branch_with_commit(repo)
    assert _local_base(repo) == "trunk"


def test_on_the_default_branch_there_is_no_local_base(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "main")
    assert _local_base(repo) == ""


def test_no_main_or_master_means_no_local_base(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "work")
    _branch_with_commit(repo)
    assert _local_base(repo) == ""


def test_a_default_branch_with_unrelated_history_is_not_a_local_base(tmp_path: Path) -> None:
    """A three-dot diff against a branch with no merge base would fail."""
    repo = _repo(tmp_path, "main")
    _git(repo, "switch", "-q", "--orphan", "feature")
    (repo / "c.txt").write_text("c\n", encoding="utf-8")
    _git(repo, "add", "c.txt")
    _git(repo, "commit", "-qm", "c")
    assert _local_base(repo) == ""


def test_on_main_an_older_master_is_not_a_local_base(tmp_path: Path) -> None:
    """The first branch that exists is the default; the search never falls through."""
    repo = _repo(tmp_path, "main")
    _git(repo, "branch", "master")
    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-qm", "b")
    assert _local_base(repo) == ""


def test_a_tag_named_like_the_default_branch_does_not_replace_it(tmp_path: Path) -> None:
    """Git prefers a tag over a branch of the same name, so bare names are ambiguous."""
    repo = _repo(tmp_path, "main")
    _branch_with_commit(repo)
    _git(repo, "tag", "main", "HEAD")
    script = (
        _detection_snippet()
        + '\nprintf "%s|%s|" "$LOCAL_BASE" "$LOCAL_BASE_REF"'
        + '\ngit diff --name-only "$LOCAL_BASE_REF...HEAD"\n'
    )
    result = subprocess.run(
        ["bash", "-c", script], cwd=repo, capture_output=True, text=True, env=_env(), check=True
    )
    assert result.stdout == "main|refs/heads/main|b.txt\n"
    text = _read("lp-review.md")
    case_2 = _section(text, "**Case 2:", "**Both cases share")
    assert "with `$LOCAL_BASE_REF` in place of\n  `origin/main` everywhere" in case_2
    assert "`review_base_sha = git merge-base <LOCAL_BASE_REF> HEAD`" in case_2
    assert "`$LOCAL_BASE` in place of" not in text


def test_empty_scope_is_reported_as_nothing_to_review() -> None:
    text = _read("lp-review.md")
    case2 = _section(text, "**Case 2: `HAS_HEAD == yes` AND `HAS_REMOTE == no`", "**Both cases share")
    assert "[local-base]" in case2
    assert "review_scope_mode = local-base" in case2
    assert "Nothing to review:" in case2
    assert "Never\n  report an empty scope as a clean review." in case2
    step2 = _section(text, "## Step 2: Pre-dispatch Secret Scan", "## Step 3:")
    assert "**Local-base mode** (`LOCAL_BASE` set)" in step2
