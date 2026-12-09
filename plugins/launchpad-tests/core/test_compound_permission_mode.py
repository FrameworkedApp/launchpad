"""The compound loop's permissionMode setting picks the agent CLI's command line.

`auto` (the default) uses each CLI's own auto mode; `bypass` is an explicit
opt-in that keeps the old full-bypass command lines. Any value other than the
exact strings `auto` and `bypass` is refused when lib.sh is sourced. LaunchPad
supports Claude Code and Codex only, so `tool: gemini` is refused the same
way, in either mode.

The tests render lib.sh from its template, write it beside a config.json in a
temporary `scripts/compound/`, put stub `claude` and `codex` commands first
on PATH (each prints its arguments and its stdin), source the script and pipe
a prompt into `ai_run`. There is no `gemini` stub, so the Gemini refusal is
shown to come before the CLI lookup.
"""

from __future__ import annotations

import json
import os
import re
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
    lib = InfrastructureRenderer().render_to_string(
        "scripts/compound/lib.sh.j2", _IDENTITY
    )
    (compound / "lib.sh").write_text(lib, encoding="utf-8")
    (compound / "config.json").write_text(json.dumps(config), encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name in ("claude", "codex"):
        stub = stubs / name
        stub.write_text(_STUB, encoding="utf-8")
        stub.chmod(0o755)
    return compound


def _run(
    tmp_path: Path, config: dict[str, object], *, source_only: bool = False
) -> subprocess.CompletedProcess[str]:
    compound = _project(tmp_path, config)
    env = {
        **os.environ,
        "PATH": f"{tmp_path / 'stubs'}{os.pathsep}{os.environ['PATH']}",
    }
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
    return [
        line[len("arg:") :] for line in stdout.splitlines() if line.startswith("arg:")
    ]


def _stdin(stdout: str) -> str:
    return next(
        line[len("stdin:") :]
        for line in stdout.splitlines()
        if line.startswith("stdin:")
    )


@pytest.mark.parametrize(
    ("tool", "mode", "expected_args", "prompt_on_stdin"),
    [
        ("claude", "auto", ["--permission-mode", "auto", "--print"], True),
        ("claude", "bypass", ["--dangerously-skip-permissions", "--print"], True),
        ("codex", "auto", ["exec", "--approve-for-me", _PROMPT], False),
        (
            "codex",
            "bypass",
            ["exec", "--dangerously-bypass-approvals-and-sandbox", _PROMPT],
            False,
        ),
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
    result = _run(
        tmp_path, {"tool": "claude", "permissionMode": value}, source_only=True
    )
    assert result.returncode != 0
    assert "Invalid permissionMode" in result.stderr
    assert _MODES in result.stderr
    assert "sourced" not in result.stdout


@pytest.mark.parametrize(
    "config", [{}, {"permissionMode": "auto"}, {"permissionMode": "bypass"}]
)
def test_gemini_is_not_supported_in_any_mode(
    tmp_path: Path, config: dict[str, object]
) -> None:
    result = _run(tmp_path, {"tool": "gemini", **config}, source_only=True)
    assert result.returncode != 0
    assert "Gemini CLI is not supported" in result.stderr
    assert "LaunchPad supports Claude Code and Codex" in result.stderr
    assert '"tool" to "claude" or "codex"' in result.stderr
    assert "CLI not found" not in result.stderr
    assert "sourced" not in result.stdout


def test_unsupported_mode_message_names_only_claude_and_codex() -> None:
    lib = InfrastructureRenderer().render_to_string(
        "scripts/compound/lib.sh.j2", _IDENTITY
    )
    assert "Valid tools: claude, codex." in lib
    assert "--approval-mode=yolo" not in lib
    assert "gemini:" not in lib


def test_env_local_exports_only_key_shaped_names(tmp_path: Path) -> None:
    """lib.sh exports the `.env.local` lines its pattern matches, and no others.

    `GEMINI_*` is not in the pattern, so a `GEMINI_MODEL` line stays out of the
    agent CLI's environment; `GEMINI_API_KEY` is still exported by `*_API_KEY`.
    """
    compound = _project(tmp_path, {"tool": "claude"})
    (tmp_path / "project" / ".env.local").write_text(
        "GEMINI_MODEL=m\nGEMINI_API_KEY=k\nOPENAI_ORG=o\nPLAIN_SETTING=p\n",
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "PATH": f"{tmp_path / 'stubs'}{os.pathsep}{os.environ['PATH']}",
    }
    for name in ("GEMINI_MODEL", "GEMINI_API_KEY", "OPENAI_ORG", "PLAIN_SETTING"):
        env.pop(name, None)
    script = (
        f'source "{compound / "lib.sh"}" && '
        'env | grep -E "^(GEMINI_MODEL|GEMINI_API_KEY|OPENAI_ORG|PLAIN_SETTING)=" | sort'
    )
    result = subprocess.run(
        ["bash", "-c", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    exported = [line for line in result.stdout.splitlines() if not line.startswith("[")]
    assert exported == ["GEMINI_API_KEY=k", "OPENAI_ORG=o"], result.stderr


def test_readme_lists_the_exported_patterns_exactly() -> None:
    """Row 4 of the plugin README names the same patterns lib.sh exports."""
    lib = InfrastructureRenderer().render_to_string(
        "scripts/compound/lib.sh.j2", _IDENTITY
    )
    match = re.search(r"^\s*(\*_API_KEY\|[^)]*)\)$", lib, re.MULTILINE)
    assert match is not None
    patterns = match.group(1).split("|")
    readme = (SCRIPTS_DIR.parent / "README.md").read_text(encoding="utf-8")
    listed = "(" + ", ".join(f"`{p}`" for p in patterns) + ")"
    assert listed in readme
