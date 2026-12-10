"""The `design:` section of `.launchpad/config.yml` in plugin-config-loader.py.

One parametrized test covers the loader rules (defaults, enums, the unquoted
`off` reading, invalid values, `canvas_file` and the dropped `paper_file`);
four CLI tests cover
`--section design`, `--section all`, `--get-config-value` and `--strict`.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

_LOADER_PATH = Path(__file__).resolve().parents[2] / "launchpad" / "scripts" / "plugin-config-loader.py"
_spec = importlib.util.spec_from_file_location(
    "plugin_config_loader_design", _LOADER_PATH
)
assert _spec is not None and _spec.loader is not None
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
load = _mod.load

DEFAULTS = {"canvas": "none", "reference_capture": "auto", "canvas_file": ""}


def _repo(tmp_path: Path, config_yml: str | None) -> Path:
    if config_yml is not None:
        (tmp_path / ".launchpad").mkdir()
        (tmp_path / ".launchpad" / "config.yml").write_text(
            config_yml, encoding="utf-8"
        )
    return tmp_path


CASES = [
    pytest.param(None, DEFAULTS, [], id="no-config-file"),
    pytest.param("overwrite: prompt\n", DEFAULTS, [], id="no-design-key"),
    pytest.param("design:\n", DEFAULTS, [], id="design-null"),
    pytest.param(
        "design: auto\n", DEFAULTS, ["design: expected mapping"], id="not-mapping"
    ),
    pytest.param(
        "design: [a, b]\n", DEFAULTS, ["design: expected mapping"], id="list"
    ),
    pytest.param(
        "design:\n  canvas: paper\n  reference_capture: rea\n"
        '  canvas_file: "Acme Specimen"\n',
        {"canvas": "paper", "reference_capture": "rea", "canvas_file": "Acme Specimen"},
        [],
        id="all-valid",
    ),
    pytest.param(
        "design:\n  canvas: claude-design\n  reference_capture: browser\n",
        {**DEFAULTS, "canvas": "claude-design", "reference_capture": "browser"},
        [],
        id="claude-design-browser",
    ),
    pytest.param(
        "design:\n  canvas: figma\n",
        DEFAULTS,
        ["design.canvas='figma': expected paper|claude-design|none"],
        id="figma-dropped",
    ),
    pytest.param(
        "design:\n  reference_capture: fetch\n",
        {**DEFAULTS, "reference_capture": "fetch"},
        [],
        id="fetch",
    ),
    pytest.param(
        'design:\n  reference_capture: "off"\n',
        {**DEFAULTS, "reference_capture": "off"},
        [],
        id="quoted-off",
    ),
    pytest.param(
        "design:\n  reference_capture: off\n",
        {**DEFAULTS, "reference_capture": "off"},
        [],
        id="unquoted-off",
    ),
    pytest.param(
        "design:\n  reference_capture: no\n",
        {**DEFAULTS, "reference_capture": "off"},
        [],
        id="unquoted-no",
    ),
    pytest.param(
        "design:\n  reference_capture: on\n",
        DEFAULTS,
        ["design.reference_capture=True: expected auto|rea|browser|fetch|off"],
        id="yaml-true",
    ),
    pytest.param(
        "design:\n  reference_capture: always\n",
        DEFAULTS,
        ["design.reference_capture='always': expected auto|rea|browser|fetch|off"],
        id="unknown-string",
    ),
    pytest.param(
        "design:\n  canvas: off\n",
        DEFAULTS,
        ["design.canvas=False: expected paper|claude-design|none"],
        id="canvas-yaml-false",
    ),
    pytest.param(
        "design:\n  canvas: sketch\n",
        DEFAULTS,
        ["design.canvas='sketch': expected paper|claude-design|none"],
        id="canvas-unknown",
    ),
    pytest.param(
        "design:\n  canvas: 3\n",
        DEFAULTS,
        ["design.canvas=3: expected paper|claude-design|none"],
        id="canvas-int",
    ),
    pytest.param(
        "design:\n  canvas_file:\n",
        DEFAULTS,
        [],
        id="canvas-file-null",
    ),
    pytest.param(
        "design:\n  canvas_file: 42\n",
        DEFAULTS,
        ["design.canvas_file=42: expected string"],
        id="canvas-file-int",
    ),
    pytest.param(
        'design:\n  canvas: none\n  paper_file: ""\n',
        DEFAULTS,
        [],
        id="paper-file-from-2-6-0-ignored",
    ),
    pytest.param(
        "design:\n  paper_file: Specimen\n",
        DEFAULTS,
        [],
        id="paper-file-not-read",
    ),
    pytest.param(
        "design:\n  canvas: paper\n  extra: 1\n",
        {**DEFAULTS, "canvas": "paper"},
        [],
        id="unknown-key-ignored",
    ),
]


@pytest.mark.parametrize(("config_yml", "expected", "expected_errors"), CASES)
def test_design_loader_rules(
    tmp_path: Path,
    config_yml: str | None,
    expected: dict[str, str],
    expected_errors: list[str],
) -> None:
    cfg = load(_repo(tmp_path, config_yml))
    assert cfg["design"] == expected
    assert cfg["__errors__"] == expected_errors


def _cli(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(_LOADER_PATH), f"--repo-root={repo}", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_section_design_prints_the_block(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "design:\n  reference_capture: browser\n")
    r = _cli(repo, "--section", "design")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {**DEFAULTS, "reference_capture": "browser"}


def test_cli_section_all_includes_design(tmp_path: Path) -> None:
    repo = _repo(tmp_path, None)
    r = _cli(repo, "--section", "all")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["design"] == DEFAULTS


def test_cli_get_config_value_reads_design_key(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "design:\n  reference_capture: off\n")
    r = _cli(repo, "--get-config-value", "design.reference_capture")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == "off"


def test_cli_strict_exits_1_on_design_error(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "design:\n  canvas: sketch\n")
    r = _cli(repo, "--strict", "--section", "design")
    assert r.returncode == 1
    assert (
        "WARN: design.canvas='sketch': expected paper|claude-design|none" in r.stderr
    )
