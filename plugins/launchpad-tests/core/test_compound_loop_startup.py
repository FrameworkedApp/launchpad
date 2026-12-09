"""loop.sh stops when the agent CLI fails on the first iteration.

A failure on the first iteration means the CLI could not run in the chosen
permission mode (an older CLI, or a model or account without auto mode).
Retrying the same command up to maxIterations only repeats the failure, so the
loop stops with the tool's output and a hint. In auto mode the hint is to
update the CLI only when one output line is a parser error that rejects the
auto-mode flag (it names the flag and reports an unknown, unrecognized,
unexpected or invalid option, argument or value, or an argument that "is
invalid"), and
to check the CLI's sign-in and connection otherwise; it never suggests bypass.
Once an iteration has run, a failed iteration is reported and the loop
continues, as before.

The tests render lib.sh and loop.sh from their templates into a temporary
`scripts/compound/`, with a prd.json and a prompt file, and put a stub
`claude` first on PATH. The stub counts its runs in a file and fails as the
test's plan says.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "launchpad" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from plugin_default_generators.infrastructure_renderer import (  # noqa: E402
    InfrastructureRenderer,
)

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("jq") is None,
    reason="bash and jq are required",
)

# The templates use no identity value; placeholders satisfy the renderer.
_IDENTITY = {
    "project_name": "test-proj",
    "email": "<email>",
    "repo_url": "<repo-url>",
    "license": "MIT",
    "copyright_holder": "<copyright-holder>",
}

_STUB = """#!/bin/sh
cat >/dev/null
n=$(cat "$STUB_COUNT" 2>/dev/null || echo 0)
n=$((n + 1))
echo "$n" > "$STUB_COUNT"
case "$STUB_PLAN" in
  fail-all) echo "error: unknown option '--permission-mode'"; exit 3 ;;
  fail-auth) echo "Invalid API key. Please run /login"; exit 1 ;;
  fail-auth-flag) echo "claude --permission-mode auto: Invalid API key. Please run /login"; echo "error: unrecognized argument '--model'"; exit 1 ;;
  fail-choice) echo "error: option '--permission-mode <mode>' argument 'auto' is invalid. Allowed choices are acceptEdits, bypassPermissions, default, plan."; exit 1 ;;
  fail-codex-flag) echo "error: unexpected argument '--approve-for-me' found"; exit 2 ;;
  fail-later) if [ "$n" -ge 2 ]; then echo "iteration failed"; exit 4; fi ;;
  complete) echo "<promise>COMPLETE</promise>"; exit 0 ;;
  complete-then-fail) if [ "$n" -ge 2 ]; then echo "<promise>COMPLETE</promise>"; exit 5; fi ;;
esac
echo "ran iteration $n"
"""


def _hint(stderr: str) -> str:
    """The hint the loop prints after the CLI's output."""
    _, marker, hint = stderr.partition("Its output is above.")
    assert marker, stderr
    return hint


def _loop(
    tmp_path: Path, plan: str, mode: str = "auto", tool: str = "claude"
) -> tuple[subprocess.CompletedProcess[str], int]:
    compound = tmp_path / "project" / "scripts" / "compound"
    compound.mkdir(parents=True)
    renderer = InfrastructureRenderer()
    for name in ("lib.sh", "loop.sh"):
        path = compound / name
        path.write_text(renderer.render_to_string(f"scripts/compound/{name}.j2", _IDENTITY), encoding="utf-8")
        path.chmod(0o755)
    config = {"tool": tool, "permissionMode": mode, "maxIterations": 2}
    (compound / "config.json").write_text(json.dumps(config), encoding="utf-8")
    (compound / "prd.json").write_text(json.dumps({"tasks": []}), encoding="utf-8")
    (compound / "iteration-claude.md").write_text("do the next task\n", encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    stub = stubs / tool
    stub.write_text(_STUB, encoding="utf-8")
    stub.chmod(0o755)
    count = tmp_path / "count"
    env = {
        **os.environ,
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "STUB_COUNT": str(count),
        "STUB_PLAN": plan,
    }
    result = subprocess.run(
        ["bash", str(compound / "loop.sh")],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )
    runs = int(count.read_text(encoding="utf-8")) if count.exists() else 0
    return result, runs


def test_a_cli_that_fails_on_the_first_iteration_stops_the_loop(tmp_path: Path) -> None:
    result, runs = _loop(tmp_path, "fail-all")
    assert runs == 1
    assert result.returncode == 3
    assert "error: unknown option '--permission-mode'" in result.stderr
    assert "claude exited with status 3 on the first iteration (permission mode: auto)" in result.stderr
    assert "did not accept auto mode. Update it" in _hint(result.stderr)
    assert "bypass" not in _hint(result.stderr)
    assert "Iteration 2 of 2" not in result.stdout


def test_a_claude_without_the_auto_choice_gets_the_update_hint(tmp_path: Path) -> None:
    """The commander error an older Claude Code prints for `--permission-mode auto`."""
    result, runs = _loop(tmp_path, "fail-choice")
    assert runs == 1
    assert result.returncode == 1
    hint = _hint(result.stderr)
    assert "The claude CLI did not accept auto mode. Update it" in hint
    assert "bypass" not in hint


def test_a_rejected_codex_flag_also_gets_the_update_hint(tmp_path: Path) -> None:
    result, runs = _loop(tmp_path, "fail-codex-flag", tool="codex")
    assert runs == 1
    assert result.returncode == 2
    assert "codex exited with status 2 on the first iteration (permission mode: auto)" in result.stderr
    hint = _hint(result.stderr)
    assert "The codex CLI did not accept auto mode. Update it" in hint
    assert "bypass" not in hint


@pytest.mark.parametrize("plan", ["fail-auth", "fail-auth-flag"])
def test_any_other_first_failure_in_auto_names_no_update_or_bypass(tmp_path: Path, plan: str) -> None:
    """A login error gets the sign-in hint, even when its output names the flag.

    In `fail-auth-flag` one line names the flag and another is a parser error
    for a different flag, so only a match on a single line gives the update hint.
    """
    result, runs = _loop(tmp_path, plan)
    assert runs == 1
    assert result.returncode == 1
    assert "(permission mode: auto)" in result.stderr
    hint = _hint(result.stderr)
    assert "is signed in and can reach its service" in hint
    assert "Update it" not in hint
    assert "bypass" not in hint


def test_bypass_mode_failure_names_no_bypass_hint(tmp_path: Path) -> None:
    result, runs = _loop(tmp_path, "fail-all", mode="bypass")
    assert runs == 1
    assert result.returncode == 3
    assert "(permission mode: bypass)" in result.stderr
    assert '"permissionMode": "bypass"' not in result.stderr


def test_a_failure_after_a_run_is_reported_and_the_loop_continues(tmp_path: Path) -> None:
    result, runs = _loop(tmp_path, "fail-later")
    assert runs == 2
    assert result.returncode == 1
    assert "Iteration 2: claude exited with status 4." in result.stdout
    assert "Reached max iterations (2)" in result.stdout


def test_completion_still_ends_the_loop(tmp_path: Path) -> None:
    result, runs = _loop(tmp_path, "complete")
    assert runs == 1
    assert result.returncode == 0
    assert "Compound Product completed all tasks!" in result.stdout


def test_a_failed_run_that_prints_the_marker_does_not_complete_the_loop(tmp_path: Path) -> None:
    """The completion marker counts only from an iteration that exited 0."""
    result, runs = _loop(tmp_path, "complete-then-fail")
    assert runs == 2
    assert result.returncode == 1
    assert "Iteration 2: claude exited with status 5." in result.stdout
    assert "printed the completion marker but exited with status 5" in result.stdout
    assert "completed all tasks" not in result.stdout
    assert "Reached max iterations (2)" in result.stdout
