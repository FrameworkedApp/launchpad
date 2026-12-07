"""`/lp-plan` loads copy in Step 2a and runs copy review in Step 2c itself.

The separate copy commands were folded into `/lp-plan`; the absence of
their names is checked by the repository-wide removed-name sweep.
"""

from __future__ import annotations

from pathlib import Path

PLAN = Path(__file__).resolve().parents[2] / "launchpad" / "commands" / "lp-plan.md"


def _between(text: str, start: str, end: str) -> str:
    return text[text.index(start) : text.index(end)]


def test_step_2a_reads_growth_copy() -> None:
    text = PLAN.read_text(encoding="utf-8")
    assert "docs/growth/copy/" in _between(text, "### Step 2a:", "### Step 2b:")


def test_step_2c_dispatches_copy_review_agents() -> None:
    text = PLAN.read_text(encoding="utf-8")
    assert "review_copy_agents" in _between(text, "### Step 2c:", "## Step 3:")


def test_no_step_2d() -> None:
    assert "Step 2d" not in PLAN.read_text(encoding="utf-8")
