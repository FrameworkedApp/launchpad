"""The compound loop's permissionMode setting picks the agent CLI's command line.

`auto` (the default) uses each CLI's own auto mode; `bypass` is an explicit
opt-in that keeps the old full-bypass command lines. Gemini has no auto mode,
so `tool: gemini` with `auto` is refused when lib.sh is sourced. Any value
other than the exact strings `auto` and `bypass` is refused the same way.

The tests render lib.sh from its template, write it beside a config.json in a
temporary `scripts/compound/`, put stub `claude`, `codex` and `gemini`
commands first on PATH (each prints its arguments and its stdin), source the
script and pipe a prompt into `ai_run`.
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

# lib.sh.j2 uses no identity value; placeholders satisfy the renderer.
_IDENTITY = {
    "project_name": "test-proj",
    "email": "<email>",
    "repo_url": "<repo-url>",
    "license": "MIT",
    "copyright_holder": "<copyright-holder>",
}

_STUB = """#!/bin/sh
for a in "$@"; do printf 'arg:%s\\n' "$a"; done
printf 'stdin:%s\\n' "$(cat)"
"""

_PROMPT = "do the next task"
_MODES = "auto, bypass"


def _project(tmp_path: Path, config: dict[str, object]) -> Path:
    compound = tmp_path / "project" / "scripts" / "compound"
    compound.mkdir(parents=True)
    lib = InfrastructureRenderer().render_to_string("scripts/compound/lib.sh.j2", _IDENTITY)
    (compound / "lib.sh").write_text(lib, encoding="utf-8")
    (compound / "config.json").write_text(json.dumps(config), encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name in ("claude", "codex", "gemini"):
        stub = stubs / name
        stub.write_text(_STUB, encoding="utf-8")
        stub.chmod(0o755)
    return compound


def _run(
    tmp_path: Path, config: dict[str, object], *, source_only: bool = False
) -> subprocess.CompletedProcess[str]:
    compound = _project(tmp_path, config)
    env = {**os.environ, "PATH": f"{tmp_path / 'stubs'}{os.pathsep}{os.environ['PATH']}"}
    then = "echo sourced" if source_only else f'printf %s "{_PROMPT}" | ai_run'
    script = f'source "{compound / "lib.sh"}" && {then}'
    return subprocess.run(
        ["bash", "-c", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )


def _args(stdout: str) -> list[str]:
    return [line[len("arg:") :] for line in stdout.splitlines() if line.startswith("arg:")]


def _stdin(stdout: str) -> str:
    return next(line[len("stdin:") :] for line in stdout.splitlines() if line.startswith("stdin:"))


@pytest.mark.parametrize(
    ("tool", "mode", "expected_args", "prompt_on_stdin"),
    [
        ("claude", "auto", ["--permission-mode", "auto", "--print"], True),
        ("claude", "bypass", ["--dangerously-skip-permissions", "--print"], True),
        ("codex", "auto", ["exec", "--approve-for-me", _PROMPT], False),
        ("codex", "bypass", ["exec", "--dangerously-bypass-approvals-and-sandbox", _PROMPT], False),
        ("gemini", "bypass", ["--approval-mode=yolo"], True),
    ],
)
def test_tool_and_mode_select_the_command_line(
    tmp_path: Path,
    tool: str,
    mode: str,
    expected_args: list[str],
    prompt_on_stdin: bool,
) -> None:
    result = _run(tmp_path, {"tool": tool, "permissionMode": mode})
    assert result.returncode == 0, result.stderr
    assert _args(result.stdout) == expected_args
    assert _stdin(result.stdout) == (_PROMPT if prompt_on_stdin else "")
    assert f"Agent CLI: {tool}, permission mode: {mode}" in result.stdout


def test_absent_key_means_auto(tmp_path: Path) -> None:
    result = _run(tmp_path, {"tool": "claude"})
    assert result.returncode == 0, result.stderr
    assert _args(result.stdout) == ["--permission-mode", "auto", "--print"]
    assert "permission mode: auto" in result.stdout


@pytest.mark.parametrize(
    "value", ["Bypass", "auto ", "", "yolo", "auto\n", None, True, 1, ["auto"]]
)
def test_any_other_value_stops_sourcing(tmp_path: Path, value: object) -> None:
    result = _run(tmp_path, {"tool": "claude", "permissionMode": value}, source_only=True)
    assert result.returncode != 0
    assert "Invalid permissionMode" in result.stderr
    assert _MODES in result.stderr
    assert "sourced" not in result.stdout


def test_gemini_with_auto_stops_sourcing(tmp_path: Path) -> None:
    result = _run(tmp_path, {"tool": "gemini", "permissionMode": "auto"}, source_only=True)
    assert result.returncode != 0
    assert "Gemini CLI has no unattended mode" in result.stderr
    assert '"permissionMode": "bypass"' in result.stderr
    assert "sourced" not in result.stdout


def test_gemini_without_the_key_stops_sourcing(tmp_path: Path) -> None:
    result = _run(tmp_path, {"tool": "gemini"}, source_only=True)
    assert result.returncode != 0
    assert "Gemini CLI has no unattended mode" in result.stderr
