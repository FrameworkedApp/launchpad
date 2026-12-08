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
