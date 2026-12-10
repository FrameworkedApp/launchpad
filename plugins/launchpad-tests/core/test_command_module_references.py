"""Commands name plugin scripts that exist, and the stack filter runs as a command.

`/lp-review` and `/lp-harden-plan` once told the agent to call
`plugin_agent_scope_filter.filter_agents_by_stacks(...)` with stacks from
`plugin_config_loader.read_stacks(...)`. The files are hyphenated
(`plugin-agent-scope-filter.py`, `plugin-config-loader.py`), so a plain import
failed, the pass-through fallback ran, and every stack's reviewers were
dispatched. Step 3 now runs the filter script by its path.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2] / "launchpad"
SCRIPTS = PLUGIN / "scripts"
FILTER = SCRIPTS / "plugin-agent-scope-filter.py"
MODULE_REF = re.compile(r"\bplugin_[a-z0-9_]+(?=\.)")


def _resolves(module: str) -> bool:
    return (SCRIPTS / f"{module}.py").is_file() or (SCRIPTS / module).is_dir()


def _plugin_markdown() -> list[Path]:
    return sorted(
        path
        for folder in ("commands", "skills", "agents")
        for path in (PLUGIN / folder).rglob("*.md")
    )


def test_the_check_rejects_the_old_module_names() -> None:
    old = "`plugin_agent_scope_filter.filter_agents_by_stacks(` and `plugin_config_loader.read_stacks(`"
    names = MODULE_REF.findall(old)
    assert names == ["plugin_agent_scope_filter", "plugin_config_loader"]
    assert not any(_resolves(name) for name in names)
    assert _resolves("plugin_default_generators")


def test_every_named_plugin_module_resolves_to_a_script() -> None:
    unresolved = [
        f"{path.relative_to(PLUGIN)}: {name}"
        for path in _plugin_markdown()
        for name in MODULE_REF.findall(path.read_text(encoding="utf-8"))
        if not _resolves(name)
    ]
    assert unresolved == []


@pytest.mark.parametrize("command", ["lp-review.md", "lp-harden-plan.md"])
def test_step_3_runs_the_filter_script_by_path(command: str) -> None:
    text = (PLUGIN / "commands" / command).read_text(encoding="utf-8")
    assert 'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/plugin-agent-scope-filter.py"' in text
    assert FILTER.is_file()


def _filter(tmp_path: Path, agents: list[str], *flags: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / ".launchpad").mkdir(exist_ok=True)
    (tmp_path / ".launchpad" / "config.yml").write_text("stacks: [generic]\n", encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(FILTER), "--repo-root", str(tmp_path), *flags],
        input=json.dumps({"agents": agents}),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_filter_command_drops_other_stacks_and_unknown_names(tmp_path: Path) -> None:
    result = _filter(
        tmp_path,
        ["lp-testing-reviewer", "lp-foad-go-reviewer", "lp-not-real-agent"],
        "--raise-on-no-match",
    )
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["stacks"] == ["generic"]
    assert out["agents"] == ["lp-testing-reviewer"]
    assert out["dropped"] == ["lp-not-real-agent"]


def test_filter_command_exits_3_when_no_agent_matches(tmp_path: Path) -> None:
    result = _filter(tmp_path, ["lp-foad-go-reviewer"], "--raise-on-no-match")
    assert result.returncode == 3
    assert result.stderr.startswith("NoMatchingAgentsError:")
    assert result.stdout == ""


def _filter_raw(tmp_path: Path, stdin: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / ".launchpad").mkdir(exist_ok=True)
    (tmp_path / ".launchpad" / "config.yml").write_text("stacks: [generic]\n", encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(FILTER), "--repo-root", str(tmp_path)],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_filter_command_exits_1_on_input_it_cannot_parse(tmp_path: Path) -> None:
    """Exit 1 is the signal the commands' pass-through fallback acts on."""
    result = _filter_raw(tmp_path, "not json")
    assert result.returncode == 1
    assert result.stderr.startswith("JSONDecodeError:")
    assert result.stdout == ""


def test_filter_command_keeps_a_project_agent_whose_scope_matches(tmp_path: Path) -> None:
    request = {
        "agents": ["lp-testing-reviewer", "project-reviewer", "project-go-reviewer"],
        "project_scopes": {"project-reviewer": "stack:any", "project-go-reviewer": "stack:go"},
    }
    result = _filter_raw(tmp_path, json.dumps(request))
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["agents"] == ["lp-testing-reviewer", "project-reviewer"]
    assert out["dropped"] == []


def test_filter_command_exits_1_on_an_invalid_project_scope(tmp_path: Path) -> None:
    request = {"agents": ["project-reviewer"], "project_scopes": {"project-reviewer": "bogus"}}
    result = _filter_raw(tmp_path, json.dumps(request))
    assert result.returncode == 1
    assert result.stderr.startswith("ValueError:")
    assert result.stdout == ""


def _harden_step_3() -> str:
    text = (PLUGIN / "commands" / "lp-harden-plan.md").read_text(encoding="utf-8")
    start = text.index("## Step 3: Dispatch Code-Focused Agents")
    return text[start : text.index("## Step 3.5", start)]


def test_harden_plan_resolves_agents_before_filtering() -> None:
    step = _harden_step_3()
    assert step.index("**Agent resolution:**") < step.index("**Pre-filter")
    assert "`.claude/agents/**`" in step
    assert "`STACK_SCOPE_REGEX`" in step


def test_harden_plan_filter_request_keeps_a_project_agent(tmp_path: Path) -> None:
    """Send the request exactly as Step 3 builds it: only the keys it names."""
    step = _harden_step_3()
    template = re.search(r"printf '%s' '(\{.*\})'", step)
    assert template is not None
    keys = re.findall(r'"([a-z_]+)": <[^>]+>', template.group(1))
    values = {
        "agents": ["lp-testing-reviewer", "project-reviewer"],
        "project_scopes": {"project-reviewer": "stack:any"},
    }
    request = {key: values[key] for key in keys}
    result = _filter_raw(tmp_path, json.dumps(request))
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["agents"] == ["lp-testing-reviewer", "project-reviewer"]
    assert out["dropped"] == []


def test_harden_plan_skips_specialists_when_none_fits_the_stack(tmp_path: Path) -> None:
    """A valid zero-match result goes to the document reviewers, not to pass-through."""
    step = _harden_step_3()
    command = re.search(r"plugin-agent-scope-filter\.py\" (.*)\n", step)
    assert command is not None
    flags = command.group(1).split()
    assert "--raise-on-no-match" in flags
    (tmp_path / ".launchpad").mkdir()
    (tmp_path / ".launchpad" / "config.yml").write_text("stacks: [generic]\n", encoding="utf-8")
    flags[flags.index(".")] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, str(FILTER), *flags],
        input=json.dumps({"agents": ["lp-foad-go-reviewer"], "project_scopes": {}}),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 3, result.stderr
    no_match = step[step.index("**No specialist fits the stack:**") : step.index("**Pass-through fallback**")]
    assert "exit 3" in no_match
    assert "Dispatch no code-focused agent" in no_match
    assert "continue to Step 3.5" in no_match
    fallback = step[step.index("**Pass-through fallback**") : step.index("**Partial-drop banner**")]
    assert "any status other than 3" in fallback


def test_harden_plan_dispatches_full_only_agents_only_with_full() -> None:
    step = _harden_step_3()
    assert "- `--lightweight`: `harden_plan_agents` only." in step
    assert "- `--full`: `harden_plan_agents` followed by `harden_plan_conditional_agents`" in step
    assert "Always dispatched" not in step
    assert "Dispatch all listed agents" not in step
    assert step.count("Dispatch the survivors once") == 1
