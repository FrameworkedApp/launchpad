"""Structural contracts for the design interview and its design system guidance."""

from __future__ import annotations

import re
from pathlib import Path

_PLUGIN_ROOT = Path(__file__).resolve().parents[2]
_DEFINE_DESIGN = _PLUGIN_ROOT / "commands" / "lp-define-design.md"
_FRONTEND_SKILL = _PLUGIN_ROOT / "skills" / "lp-frontend-design" / "SKILL.md"

# Families the frontend design skill treats as overused, compared by whole name.
_OVERUSED_FAMILIES = frozenset({"Inter", "Roboto", "Arial", "Open Sans", "Lato", "Montserrat"})

# A run of capitalized words ("Plus Jakarta Sans", "Roboto Slab") is one name.
_NAME_RUN = re.compile(r"[A-Z][\w-]*(?: [A-Z][\w-]*)*")


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    """Return the body under ``heading`` up to the next heading of the same level."""
    level = heading.split(" ", 1)[0]
    start = text.index(f"\n{heading}\n")
    end = text.find(f"\n{level} ", start + 1)
    return text[start : end if end != -1 else len(text)]


def _overused_names(line: str) -> set[str]:
    return {name for name in _NAME_RUN.findall(line) if name in _OVERUSED_FAMILIES}


def test_question_counts_agree() -> None:
    text = _text(_DEFINE_DESIGN)
    intro = next(line for line in text.splitlines() if "open-ended catch-all:" in line)
    step2 = _section(text, "## Step 2: Load Context")

    assert "18 guided questions and 1 open-ended catch-all" in intro
    assert "walk you through 18 questions" in step2
    assert "Design System (9 questions)" in step2
    assert "App Flow (6 questions)" in step2
    assert "Frontend Guidelines (3 questions)" in step2
    assert "open-ended catch-all at the end" in step2
    assert "17 guided" not in text
    assert "19 questions" not in text


def test_brand_identity_frameworks_are_cited() -> None:
    ds0 = _section(_text(_DEFINE_DESIGN), "### DS-0: Brand Identity")
    part_a = ds0[ds0.index("**Part A") : ds0.index("**Part B")]
    part_b = ds0[ds0.index("**Part B") : ds0.index("**Part C")]

    assert "Jennifer Aaker's brand personality framework" in part_a
    assert '"Dimensions of Brand Personality", 1997' in part_a
    assert "Nielsen Norman Group" in part_b
    assert "four dimensions of tone of voice" in part_b


def test_font_recommendations_name_no_overused_family() -> None:
    ds3 = _section(_text(_DEFINE_DESIGN), "### DS-3: Typography")
    recommended = [line for line in ds3.splitlines() if line.startswith("**Recommended:**")]
    competence = [line for line in ds3.splitlines() if line.startswith("| Competence ")]

    assert len(recommended) == 1
    assert len(competence) == 1
    assert _overused_names(recommended[0]) == set()
    assert _overused_names(competence[0]) == set()


def test_whole_name_matching_keeps_distinct_families() -> None:
    assert _overused_names("Slab serif (Roboto Slab, Work Sans)") == set()
    assert _overused_names("Enterprise → Inter or system fonts") == {"Inter"}
    assert _overused_names("Instead of Open Sans, use Source Sans 3") == {"Open Sans"}


def test_frontend_skill_defers_to_recorded_font() -> None:
    typography = _section(_text(_FRONTEND_SKILL), "### Typography")

    assert (
        "A font recorded in the project's DESIGN_SYSTEM.md is the project's decision; "
        "use it as recorded." in typography
    )
