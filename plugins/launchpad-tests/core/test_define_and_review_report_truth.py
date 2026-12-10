"""What /lp-define and /lp-review tell the user matches what happened.

- The infrastructure consent counts executable files from the run instead of
  printing a fixed number (it once said 7 while the overlay held 12).
- /lp-define's brownfield panel reports each gate from disk and never claims
  "all gates green" when the hooks were not installed.
- /lp-review with no `origin/main` reviews the branch against a local default
  branch when HEAD is ahead of it, together with the staged, unstaged and
  untracked changes, and says plainly when there is nothing to review instead
  of reporting a clean review of an empty scope. An empty scope also clears
  the previous run's todos and summary, and /lp-commit and /lp-ship treat it
  as "no review ran".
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


def _flat(text: str) -> str:
    """The text with each run of whitespace as one space, so a reflow cannot fail a check."""
    return " ".join(text.split())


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
    assert "local-base mode runs its own detection in Step 1.A, Case 2" in _flat(detector)
    case_2 = _section(text, "**Case 2:", "**Both cases share")
    assert (
        "{ git diff --name-only -z <review_base_sha> && git diff --cached --name-only -z <review_base_sha> && git diff --cached --name-only -z HEAD && git diff --name-only -z && git ls-files --others --exclude-standard -z; }"
        " | python3 \"${CLAUDE_PLUGIN_ROOT}/scripts/db_change_detector.py\" --null --repo-root ."
    ) in case_2
    assert "with Step 1's handling of the result (fail-open included)" in _flat(case_2)


def test_local_base_review_includes_uncommitted_changes(tmp_path: Path) -> None:
    """/lp-commit stages before it reviews, so the staged changes must be in scope."""
    repo = _repo(tmp_path, "main")
    _branch_with_commit(repo)
    (repo / "staged.txt").write_text("s\n", encoding="utf-8")
    _git(repo, "add", "staged.txt")
    (repo / "a.txt").write_text("a changed\n", encoding="utf-8")
    (repo / "untracked.txt").write_text("u\n", encoding="utf-8")
    text = _read("lp-review.md")
    case_2 = _section(text, "**Case 2:", "**Both cases share")
    assert "`review_base_sha = git merge-base <LOCAL_BASE_REF> HEAD`" in case_2
    assert "Scope: the union of `git diff --name-only <review_base_sha>`" in _flat(case_2)
    assert "`git ls-files --others --exclude-standard` (untracked files)" in case_2
    assert "Diff for the agents: `git diff --no-ext-diff --no-color --no-textconv <review_base_sha>`" in _flat(case_2)
    assert "[local-base] reviewing <N> files vs local <LOCAL_BASE>, uncommitted changes included (origin/main absent)" in case_2
    flat = _flat(case_2)
    assert "`review_scope_mode = local-base`" in flat
    assert "`review_diff_base = <review_base_sha>`" in flat
    assert "`working-tree` when the scope has staged, unstaged or untracked changes" in flat
    assert "`review_commit_range = <review_base_sha>..HEAD`" in flat
    assert "uncommitted changes that are outside `review_commit_log`" in flat
    assert "uncommitted changes are not reviewed" not in text
    script = (
        _detection_snippet()
        + '\nbase=$(git merge-base "$LOCAL_BASE_REF" HEAD)'
        + '\n{ git diff --name-only "$base" && git ls-files --others --exclude-standard; } | sort\n'
    )
    result = subprocess.run(
        ["bash", "-c", script], cwd=repo, capture_output=True, text=True, env=_env(), check=True
    )
    assert result.stdout.split() == ["a.txt", "b.txt", "staged.txt", "untracked.txt"]
    step2 = _section(text, "## Step 2: Pre-dispatch Secret Scan", "## Step 3:")
    flat_step2 = _flat(step2)
    assert "of `git diff --no-ext-diff --no-color --no-textconv <review_base_sha>` (the working tree)" in flat_step2
    assert "of `git diff --cached --no-ext-diff --no-color --no-textconv <review_base_sha>` (the staged copy" in flat_step2
    assert "the full content of each untracked file in Step 1.A's scope" in flat_step2


def test_an_empty_local_base_scope_is_nothing_to_review(tmp_path: Path) -> None:
    """HEAD can be ahead of the base with no net change; that is still an empty scope."""
    repo = _repo(tmp_path, "main")
    _git(repo, "switch", "-qc", "feature")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "empty")
    script = (
        _detection_snippet()
        + '\nbase=$(git merge-base "$LOCAL_BASE_REF" HEAD)'
        + '\nprintf "%s|" "$LOCAL_BASE"'
        + '\n{ git diff --name-only "$base" && git ls-files --others --exclude-standard; } | wc -l\n'
    )
    result = subprocess.run(
        ["bash", "-c", script], cwd=repo, capture_output=True, text=True, env=_env(), check=True
    )
    assert result.stdout.replace(" ", "") == "main|0\n"
    case_2 = _flat(_section(_read("lp-review.md"), "**Case 2:", "**Both cases share"))
    local_base = case_2[: case_2.index("- Otherwise, scope")]
    assert "Empty scope: if that scope lists no file" in local_base
    assert "apply the empty-scope rule below" in local_base
    assert "the branch has no net changes against local <LOCAL_BASE>" in local_base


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
    assert "`review_base_sha = git merge-base <LOCAL_BASE_REF> HEAD`" in case_2
    assert "`$LOCAL_BASE` in place of" not in text


def test_empty_scope_is_reported_as_nothing_to_review() -> None:
    text = _read("lp-review.md")
    case2 = _section(text, "**Case 2: `HAS_HEAD == yes` AND `HAS_REMOTE == no`", "**Both cases share")
    assert "[local-base]" in case2
    assert "review_scope_mode = local-base" in case2
    assert "Nothing to review:" in case2
    flat = _flat(case2)
    assert "Never report an empty scope as a clean review." in flat
    assert "write no todos and no review summary" not in flat
    assert "**Empty-scope rule** (both Case 2 paths)" in flat
    assert "`find .harness/todos -maxdepth 1 -type f -name '*.md' -delete 2>/dev/null || true`" in flat
    assert "Leave `.harness/observations/` alone" in flat
    assert "rm -f .harness/todos/*.md" not in case2
    assert "with a `## Nothing to review` section" in flat
    assert "`## --no-context (blind): nothing to review`" in flat
    step6 = _flat(_section(text, "## Step 6: Write Outputs", "## Step 7"))
    assert "An empty scope (Step 1.A, Case 2) writes only its `Nothing to review` outcome" in step6
    contract = _flat(text[text.index("## Headless Mode Contract") :])
    assert "returns the `Nothing to review:` line as its result instead" in contract
    assert "/lp-harden-plan` (Step 3)" not in contract
    step2 = _section(text, "## Step 2: Pre-dispatch Secret Scan", "## Step 3:")
    assert "**Local-base mode** (`LOCAL_BASE` set)" in step2


@pytest.mark.parametrize(
    ("command", "later"),
    [("lp-commit.md", "Dual-pass review passed"), ("lp-ship.md", "### Auto-fix loop")],
)
def test_callers_treat_nothing_to_review_as_no_review(command: str, later: str) -> None:
    """A stale summary or empty todos must not read as two completed passes."""
    text = _flat(_read(command))
    check = text.index("the specialist pass returned the `Nothing to review:` line")
    assert check < text.index(later)
    assert "has a `## Nothing to review` section" in text
    assert "Review not run: nothing in scope" in text
    assert "never report the passes as completed or as passed" in text


def test_lp_build_does_not_mark_an_empty_scope_reviewed() -> None:
    text = _flat(_read("lp-build.md"))
    assert "`.harness/review-summary.md` exists without a `## Nothing to review` section" in text
    assert "no review ran. Do not set `reviewed`" in text


def test_an_empty_scope_keeps_deferred_items(tmp_path: Path) -> None:
    """The empty-scope cleanup removes old todos and never a `/lp-defer` item."""
    flat = _flat(_read("lp-review.md"))
    start = flat.index("(`find .harness/todos")
    command = flat[start + 2 : flat.index("`", start + 2)]
    assert command.startswith("find .harness/todos ")
    todos = tmp_path / ".harness" / "todos"
    observations = tmp_path / ".harness" / "observations"
    todos.mkdir(parents=True)
    observations.mkdir()
    (todos / "001-old-finding.md").write_text("old\n", encoding="utf-8")
    deferred = observations / "20261209-120000-deferred-item.md"
    deferred.write_text("deferred\n", encoding="utf-8")
    subprocess.run(["bash", "-c", command], cwd=tmp_path, check=True)
    assert not (todos / "001-old-finding.md").exists()
    assert deferred.read_text(encoding="utf-8") == "deferred\n"
    step6 = _flat(_section(_read("lp-review.md"), "## Step 6: Write Outputs", "## Step 7"))
    assert "leaves `.harness/observations/` alone" in step6


def test_a_staged_change_undone_in_the_working_tree_stays_in_scope(tmp_path: Path) -> None:
    """The index is what a commit takes, so the scope reads it too."""
    repo = _repo(tmp_path, "main")
    _branch_with_commit(repo)
    (repo / "a.txt").write_text("staged change\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    script = (
        _detection_snippet()
        + '\nbase=$(git merge-base "$LOCAL_BASE_REF" HEAD)'
        + '\nprintf "worktree:"; git diff --name-only "$base" | tr "\\n" " "'
        + '\nprintf "|union:"; { git diff --name-only "$base" && git diff --cached --name-only "$base"'
        + ' && git ls-files --others --exclude-standard; } | sort -u | tr "\\n" " "\n'
    )
    result = subprocess.run(
        ["bash", "-c", script], cwd=repo, capture_output=True, text=True, env=_env(), check=True
    )
    assert result.stdout == "worktree:b.txt |union:a.txt b.txt "
    case_2 = _flat(_section(_read("lp-review.md"), "**Case 2:", "**Both cases share"))
    assert "`git diff --cached --name-only <review_base_sha>` (the index against the merge base" in case_2
    assert (
        "`git diff --cached --no-ext-diff --no-color --no-textconv <review_base_sha> -- <file>`, "
        "the version a commit would take" in case_2
    )


def test_a_staged_revert_to_the_base_stays_in_scope(tmp_path: Path) -> None:
    """A staged revert that brings the branch back to the base is still a commit to review."""
    repo = _repo(tmp_path, "main")
    _git(repo, "switch", "-qc", "feature")
    (repo / "a.txt").write_text("branch change\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "change a")
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    script = (
        _detection_snippet()
        + '\nbase=$(git merge-base "$LOCAL_BASE_REF" HEAD)'
        + '\nprintf "base:"; { git diff --name-only "$base" && git diff --cached --name-only "$base"; } | tr "\\n" " "'
        + '\nprintf "|union:"; { git diff --name-only "$base" && git diff --cached --name-only "$base"'
        + ' && git diff --cached --name-only HEAD && git diff --name-only'
        + ' && git ls-files --others --exclude-standard; } | sort -u | tr "\\n" " "\n'
    )
    result = subprocess.run(
        ["bash", "-c", script], cwd=repo, capture_output=True, text=True, env=_env(), check=True
    )
    assert result.stdout == "base:|union:a.txt "
    case_2 = _flat(_section(_read("lp-review.md"), "**Case 2:", "**Both cases share"))
    assert "`git diff --cached --name-only HEAD` (the index against HEAD" in case_2
    assert "`git diff --name-only` (the working tree against the index)" in case_2
    assert "`git diff --cached --no-ext-diff --no-color --no-textconv HEAD`, what the next commit changes" in case_2
