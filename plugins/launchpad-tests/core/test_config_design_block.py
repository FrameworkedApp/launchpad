"""The generated `.launchpad/config.yml` seeds the `design:` block.

`config.yml.j2` is rendered the way `/lp-define` renders it
(`lp_define_runner.render_docs`), written to a project, and read back
through `plugin-config-loader.py`, which must return the three defaults
with no warnings. The block seeds only `reference_capture`: neither `canvas`
nor `canvas_file` is written, so a new project has not answered the Design
canvas question yet.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import yaml

_SCRIPTS = Path(__file__).resolve().parents[2] / "launchpad" / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from lp_define_runner import render_docs  # noqa: E402
from plugin_stack_adapters import generic  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "plugin_config_loader_design_block", _SCRIPTS / "plugin-config-loader.py"
)
assert _spec is not None and _spec.loader is not None
_loader = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_loader)

DEFAULTS = {"canvas": "none", "reference_capture": "auto", "canvas_file": ""}


def _render_config(repo: Path) -> str:
    rendered = render_docs(
        generic.run(),
        {"stacks": ["generic"]},
        "Example",
        repo,
        only={"config.yml"},
    )
    return rendered[".launchpad/config.yml"]


def test_rendered_config_has_design_block(tmp_path: Path) -> None:
    text = _render_config(tmp_path)
    assert yaml.safe_load(text)["design"] == {"reference_capture": "auto"}
    block = text.split("\ndesign:\n", 1)[1]
    keys = [line.split(":", 1)[0].strip() for line in block.splitlines()]
    assert "canvas" not in keys
    assert "canvas_file" not in keys
    assert "paper_file" not in text


def test_rendered_config_round_trips_through_loader(tmp_path: Path) -> None:
    text = _render_config(tmp_path)
    (tmp_path / ".launchpad").mkdir()
    (tmp_path / ".launchpad" / "config.yml").write_text(text, encoding="utf-8")
    cfg = _loader.load(tmp_path)
    assert cfg["design"] == DEFAULTS
    assert cfg["__errors__"] == []
