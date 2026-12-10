"""The compound loop's permissionMode setting picks the agent CLI's command line.

`auto` (the default) uses each CLI's own auto mode; `bypass` is an explicit
opt-in that keeps the old full-bypass command lines. Any value other than the
exact strings `auto` and `bypass` is refused when lib.sh is sourced. LaunchPad
supports Claude Code and Codex only, so any other `tool` is refused the same
way, in any mode, with a Gemini-specific message for `gemini`.

The tests render lib.sh from its template, write it beside a config.json in a
temporary `scripts/compound/`, put stub `claude`, `codex` and `aider` commands
first on PATH (each prints its arguments and its stdin), source the script and
pipe a prompt into `ai_run`. The PATH leaves out every directory that holds a
real `gemini`, so the Gemini refusal is shown to come before the CLI lookup on
any machine.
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
_AI_RUN = f'printf %s "{_PROMPT}" | ai_run'
_SOURCED = "echo sourced"
# An installed CLI that LaunchPad does not support.
_OTHER_TOOL = "aider"


def _lib() -> str:
    return InfrastructureRenderer().render_to_string(
        "scripts/compound/lib.sh.j2", _IDENTITY
    )


def _project(tmp_path: Path, config: dict[str, object]) -> Path:
    compound = tmp_path / "project" / "scripts" / "compound"
    compound.mkdir(parents=True)
    (compound / "lib.sh").write_text(_lib(), encoding="utf-8")
    (compound / "config.json").write_text(json.dumps(config), encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name in ("claude", "codex", _OTHER_TOOL):
        stub = stubs / name
        stub.write_text(_STUB, encoding="utf-8")
        stub.chmod(0o755)
    return compound


def _env(tmp_path: Path) -> dict[str, str]:
    """The stubs first, then the host PATH without any directory holding gemini."""
    host = [
        d
        for d in os.environ["PATH"].split(os.pathsep)
        if d and shutil.which("gemini", path=d) is None
    ]
    path = os.pathsep.join([str(tmp_path / "stubs"), *host])
    assert shutil.which("gemini", path=path) is None
    return {**os.environ, "PATH": path}


def _run(
    tmp_path: Path,
    config: dict[str, object],
    then: str = _AI_RUN,
    *,
    env_local: str | None = None,
    unset: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    """Source lib.sh in a fresh project, then run `then` in the same shell."""
    compound = _project(tmp_path, config)
    if env_local is not None:
        (compound.parent.parent / ".env.local").write_text(env_local, encoding="utf-8")
    env = _env(tmp_path)
    for name in unset:
        env.pop(name, None)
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
    result = _run(tmp_path, {"tool": "claude", "permissionMode": value}, _SOURCED)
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
    result = _run(tmp_path, {"tool": "gemini", **config}, _SOURCED)
    assert result.returncode != 0
    assert "Gemini CLI is not supported" in result.stderr
    assert "LaunchPad supports Claude Code and Codex" in result.stderr
    assert '"tool" to "claude" or "codex"' in result.stderr
    assert "CLI not found" not in result.stderr
    assert "sourced" not in result.stdout


@pytest.mark.parametrize("tool", [_OTHER_TOOL, "Gemini", "claude-code", ""])
@pytest.mark.parametrize("config", [{}, {"permissionMode": "bypass"}])
def test_any_other_tool_stops_sourcing(
    tmp_path: Path, tool: str, config: dict[str, object]
) -> None:
    """An unsupported tool stops lib.sh even when a CLI by that name is installed."""
    result = _run(tmp_path, {"tool": tool, **config}, _SOURCED)
    assert result.returncode != 0
    assert f'Unsupported tool "{tool}"' in result.stderr
    assert '"tool" to "claude" or "codex"' in result.stderr
    assert "CLI not found" not in result.stderr
    assert "sourced" not in result.stdout


def test_ai_run_refuses_a_tool_changed_after_sourcing(tmp_path: Path) -> None:
    """ai_run's own fallback names only the supported tools and modes."""
    result = _run(tmp_path, {"tool": "claude"}, f"TOOL={_OTHER_TOOL}; {_AI_RUN}")
    assert result.returncode != 0
    assert "Valid tools: claude, codex. Valid modes: auto, bypass." in result.stderr
    assert _args(result.stdout) == []


def test_env_local_exports_only_key_shaped_names(tmp_path: Path) -> None:
    """lib.sh exports the `.env.local` lines its pattern matches, and no others.

    `GEMINI_*` is not in the pattern, so a `GEMINI_MODEL` line stays out of the
    agent CLI's environment; `GEMINI_API_KEY` is still exported by `*_API_KEY`.
    """
    names = ("GEMINI_MODEL", "GEMINI_API_KEY", "OPENAI_ORG", "PLAIN_SETTING")
    result = _run(
        tmp_path,
        {"tool": "claude"},
        f'env | grep -E "^({"|".join(names)})=" | sort',
        env_local="GEMINI_MODEL=m\nGEMINI_API_KEY=k\nOPENAI_ORG=o\nPLAIN_SETTING=p\n",
        unset=names,
    )
    exported = [line for line in result.stdout.splitlines() if "=" in line]
    assert exported == ["GEMINI_API_KEY=k", "OPENAI_ORG=o"], result.stderr


def test_readme_lists_the_exported_patterns_exactly() -> None:
    """Row 4 of the plugin README names the same patterns lib.sh exports."""
    match = re.search(
        r"^\s*(\S+)\)\n\s*export \"\$key=\$value\"$", _lib(), re.MULTILINE
    )
    assert match is not None, "the .env.local export case arm is not in lib.sh"
    patterns = match.group(1).split("|")
    readme = (SCRIPTS_DIR.parent / "README.md").read_text(encoding="utf-8")
    row_4 = next(line for line in readme.splitlines() if line.startswith("| 4 "))
    listed = "(" + ", ".join(f"`{p}`" for p in patterns) + ")"
    assert listed in row_4
