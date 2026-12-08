"""This repository runs its own copies of scripts that `/lp-bootstrap` renders
from the infrastructure templates. Each copy listed here must stay identical
to its template (after removing a `{% raw %}` ... `{% endraw %}` wrapper), so a
change tested against the template is the change this repository runs.

Two copies differ from their templates today and are left out:
`scripts/compound/compound-learning.sh` (the repository still runs an older
version) and `scripts/maintenance/check-repo-structure.sh` (it carries a note
that applies only to this repository).
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
TEMPLATES = (
    REPO_ROOT
    / "plugins"
    / "launchpad"
    / "scripts"
    / "plugin_default_generators"
    / "infrastructure"
)

MIRRORED = (
    "scripts/agent_hydration/hydrate.sh",
    "scripts/compound/analyze-report.sh",
    "scripts/compound/board.sh",
    "scripts/compound/build.sh",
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
    template = (TEMPLATES / f"{relpath}.j2").read_text(encoding="utf-8")
    template = template.removeprefix("{% raw %}").removesuffix("{% endraw %}")
    copy = (REPO_ROOT / relpath).read_text(encoding="utf-8")
    assert copy == template, f"{relpath} differs from its template {relpath}.j2"
