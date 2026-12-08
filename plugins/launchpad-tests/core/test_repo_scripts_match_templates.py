"""This repository runs its own copies of scripts that `/lp-bootstrap` renders
from the infrastructure templates. Each copy listed here must equal its
template as the plugin's renderer renders it, so a change tested against the
template is the change this repository runs.

`scripts/maintenance/check-repo-structure.sh` is left out: it carries a note
that applies only to this repository.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = REPO_ROOT / "plugins" / "launchpad" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from plugin_default_generators.infrastructure_renderer import (  # noqa: E402
    InfrastructureRenderer,
)

# None of these templates uses an identity value; placeholders satisfy the
# renderer.
_IDENTITY = {
    "project_name": "test-proj",
    "email": "<email>",
    "repo_url": "<repo-url>",
    "license": "MIT",
    "copyright_holder": "<copyright-holder>",
}

MIRRORED = (
    "scripts/agent_hydration/hydrate.sh",
    "scripts/compound/analyze-report.sh",
    "scripts/compound/board.sh",
    "scripts/compound/build.sh",
    "scripts/compound/compound-learning.sh",
    "scripts/compound/config.json",
    "scripts/compound/contract-prompt.md",
    "scripts/compound/evaluate-prompt.md",
    "scripts/compound/evaluate.sh",
    "scripts/compound/grading-criteria.md",
    "scripts/compound/iteration-claude.md",
    "scripts/compound/lib.sh",
    "scripts/compound/loop.sh",
    "scripts/hooks/audit-skills.sh",
    "scripts/hooks/track-skill-usage.sh",
    "scripts/maintenance/detect-structure-drift.sh",
)


@pytest.mark.parametrize("relpath", MIRRORED)
def test_repository_copy_matches_its_template(relpath: str) -> None:
    rendered = InfrastructureRenderer().render_to_string(f"{relpath}.j2", _IDENTITY)
    copy = (REPO_ROOT / relpath).read_text(encoding="utf-8")
    assert copy == rendered, f"{relpath} differs from its rendered template {relpath}.j2"
