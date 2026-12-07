"""Structural contracts for the design interview and its design system guidance."""

from __future__ import annotations

import re
from pathlib import Path

_PLUGIN_ROOT = Path(__file__).resolve().parents[2] / "launchpad"
_DEFINE_DESIGN = _PLUGIN_ROOT / "commands" / "lp-define-design.md"
_FRONTEND_SKILL = _PLUGIN_ROOT / "skills" / "lp-frontend-design" / "SKILL.md"
_TYPOGRAPHY = _PLUGIN_ROOT / "skills" / "lp-frontend-design" / "references" / "typography.md"

# Families the frontend design skill and its typography reference name as
# overused, compared by whole name.
_OVERUSED_FAMILIES = ("Inter", "Roboto", "Arial", "Open Sans", "Lato", "Montserrat")

# A family matches only as a whole name: not inside a longer word, and not
# followed by a capitalized word that makes it another family ("Roboto Slab").
_FAMILY_PATTERNS = {
    family: re.compile(rf"(?<![\w-]){re.escape(family)}(?![\w-]| [A-Z])")
    for family in _OVERUSED_FAMILIES
}

_QUESTION_HEADING = re.compile(r"^### (DS|AF|FG)-\d+: ", re.MULTILINE)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    """Return the body under ``heading`` up to the next heading of the same level."""
    level = heading.split(" ", 1)[0]
    start = text.find(f"\n{heading}\n")
    assert start != -1, f"heading not found: {heading}"
    end = text.find(f"\n{level} ", start + 1)
    return text[start : end if end != -1 else len(text)]


def _between(text: str, start_marker: str, end_marker: str) -> str:
    start = text.find(start_marker)
    end = text.find(end_marker, start + 1)
    assert start != -1 and end != -1, f"markers not found: {start_marker}, {end_marker}"
    return text[start:end]


def _overused_names(line: str) -> set[str]:
    return {family for family, pattern in _FAMILY_PATTERNS.items() if pattern.search(line)}


def test_question_counts_agree_with_question_headings() -> None:
    text = _text(_DEFINE_DESIGN)
    groups = _QUESTION_HEADING.findall(text)
    total = len(groups)
    intro = [line for line in text.splitlines() if "open-ended catch-all:" in line]
    step2 = _section(text, "## Step 2: Load Context")

    assert (groups.count("DS"), groups.count("AF"), groups.count("FG")) == (9, 6, 3)
    assert total == 18
    assert len(intro) == 1
    assert f"{total} guided questions and 1 open-ended catch-all" in intro[0]
    assert f"walk you through {total} questions" in step2
    assert "Design System (9 questions)" in step2
    assert "App Flow (6 questions)" in step2
    assert "Frontend Guidelines (3 questions)" in step2
    assert "open-ended catch-all at the end" in step2
    assert "17 guided" not in text
    assert "19 questions" not in text


def test_brand_identity_frameworks_are_cited() -> None:
    ds0 = _section(_text(_DEFINE_DESIGN), "### DS-0: Brand Identity")
    part_a = _between(ds0, "**Part A", "**Part B")
    part_b = _between(ds0, "**Part B", "**Part C")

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


def test_overused_families_come_from_the_skill_and_its_reference() -> None:
    skill_rule = [
        line for line in _text(_FRONTEND_SKILL).splitlines() if "overused font" in line
    ]
    reference_rule = [
        line for line in _text(_TYPOGRAPHY).splitlines() if "Avoid the invisible defaults" in line
    ]

    assert len(skill_rule) == 1
    assert len(reference_rule) == 1
    named = _overused_names(skill_rule[0]) | _overused_names(reference_rule[0])
    assert named == set(_OVERUSED_FAMILIES)
    assert "choosing a new font" in skill_rule[0]
    assert "system" not in skill_rule[0]


def test_whole_name_matching_keeps_distinct_families() -> None:
    assert _overused_names("Slab serif (Roboto Slab, Work Sans)") == set()
    assert _overused_names("Inter Tight or International type") == set()
    assert _overused_names("Enterprise → Inter or system fonts") == {"Inter"}
    assert _overused_names("Enterprise Inter") == {"Inter"}
    assert _overused_names("Use Open Sans, not Source Sans 3") == {"Open Sans"}


def test_frontend_skill_defers_to_recorded_font() -> None:
    typography = _section(_text(_FRONTEND_SKILL), "### Typography")

    assert (
        "\n\nA font recorded in the project's DESIGN_SYSTEM.md is the project's decision; "
        "use it as recorded.\n" in typography
    )


_CONTRACT = _PLUGIN_ROOT / "skills" / "lp-frontend-design" / "references" / "design-system-contract.md"
_ROLE_KEYS = (
    "primary",
    "secondary",
    "accent",
    "background",
    "surface",
    "text-primary",
    "text-secondary",
    "success",
    "warning",
    "error",
    "info",
)
_NEW_DESIGN_FILES = (
    _CONTRACT,
    _PLUGIN_ROOT / "scripts" / "plugin-design-tokens.py",
    Path(__file__).resolve().parent / "test_design_tokens.py",
    *sorted((Path(__file__).resolve().parent / "fixtures" / "design_system").iterdir()),
)


def test_contract_file_states_its_version_and_role_keys() -> None:
    lines = _text(_CONTRACT).splitlines()
    title = next(index for index, line in enumerate(lines) if line.startswith("# "))
    first = next(line for line in lines[title + 1 :] if line.strip())

    assert first == "Contract version: 1"
    for key in _ROLE_KEYS:
        assert f"`{key}`" in _text(_CONTRACT), key


def test_frontend_skill_links_the_contract() -> None:
    assert "(references/design-system-contract.md)" in _text(_FRONTEND_SKILL)


def test_design_system_files_hold_no_em_dash() -> None:
    for path in _NEW_DESIGN_FILES:
        assert "\u2014" not in path.read_text(encoding="utf-8"), path.name


_UPDATE_SPEC = _PLUGIN_ROOT / "commands" / "lp-update-spec.md"
_SCRIPT_CALL = "python3 ${CLAUDE_PLUGIN_ROOT}/scripts/plugin-design-tokens.py"
_FILES_THAT_CALL_THE_SCRIPT = (
    _DEFINE_DESIGN,
    _UPDATE_SPEC,
    _PLUGIN_ROOT / "commands" / "lp-design-polish.md",
)
_POINTER_LINE = (
    "Already have a design system? Give me the path of its token file "
    "(.tokens.json, or a CSS file of custom properties) and I will import it. "
    "Otherwise we carry on here."
)


def test_step_3b_sits_between_step_3_and_step_4() -> None:
    text = _text(_DEFINE_DESIGN)
    step3 = text.find("\n## Step 3: Detect Mode\n")
    step3b = text.find("\n## Step 3b: Look for a Design System to Import\n")
    step4 = text.find("\n## Step 4: ")

    assert -1 < step3 < step3b < step4


def test_interview_question_headings_stay_in_order() -> None:
    headings = re.findall(r"^### ((?:DS|AF|FG)-\d+): ", _text(_DEFINE_DESIGN), re.MULTILINE)

    assert headings == (
        [f"DS-{n}" for n in range(9)]
        + [f"AF-{n}" for n in range(1, 7)]
        + [f"FG-{n}" for n in range(1, 4)]
    )


def test_pointer_line_is_printed_in_step_3b_only() -> None:
    text = _text(_DEFINE_DESIGN)
    step3b = _section(text, "## Step 3b: Look for a Design System to Import")

    assert text.count(_POINTER_LINE) == 1
    assert _POINTER_LINE in step3b


def test_template_records_the_source() -> None:
    step5 = _section(_text(_DEFINE_DESIGN), "## Step 5: Write DESIGN_SYSTEM.md")

    assert "**Source**: [interview / imported (<file>)]" in step5


def test_update_spec_leaves_imported_values_with_the_source() -> None:
    assert "That value belongs to the imported source" in _text(_UPDATE_SPEC)


def test_every_script_call_names_the_plugin_path() -> None:
    callers = set()
    for path in sorted(_PLUGIN_ROOT.rglob("*.md")):
        text = _text(path)
        for match in re.finditer(r"\S*plugin-design-tokens\.py (?:read|contrast)\b", text):
            call = text[max(match.start() - len("python3 "), 0) : match.end()]
            assert call.startswith(f"{_SCRIPT_CALL} "), (path.name, call)
            callers.add(path)
    assert callers == set(_FILES_THAT_CALL_THE_SCRIPT)


_UI_AUDITOR = _PLUGIN_ROOT / "agents" / "design" / "lp-design-ui-auditor.md"
_ALIGNMENT_CHECKER = _PLUGIN_ROOT / "agents" / "design" / "lp-design-alignment-checker.md"
_POLISH = _PLUGIN_ROOT / "commands" / "lp-design-polish.md"
_PLAN = _PLUGIN_ROOT / "commands" / "lp-plan.md"


def _token_rule() -> str:
    body = _section(_text(_CONTRACT), "## Token rule")
    rule = [line for line in body.splitlines() if line.startswith("When the header")]
    assert len(rule) == 1
    return rule[0]


def test_token_rule_is_identical_in_every_check() -> None:
    rule = _token_rule()

    assert rule.startswith("When the header of DESIGN_SYSTEM.md has `**Tokens**:`")
    for path in (_UI_AUDITOR, _ALIGNMENT_CHECKER, _POLISH):
        assert rule in _text(path).splitlines(), path.name


def test_alignment_checker_uses_recorded_ratios_only() -> None:
    assert "Never compute a ratio yourself." in _text(_ALIGNMENT_CHECKER)


def test_auditors_keep_their_read_only_tools() -> None:
    for path in (_UI_AUDITOR, _ALIGNMENT_CHECKER):
        assert "\ntools: Read, Grep, Glob\n" in _text(path), path.name


def test_first_draft_loads_imported_stylesheets_before_building() -> None:
    step = _between(_text(_PLAN), "### Step 2a:", "### Step 2b:")
    build = step.find("**Build:**")
    load_rule = step.find("**Load rule (every run of Step 2a).**")
    question = step.find('"Add these imports to <stylesheet>? Each file is loaded whole, as it is."')
    build_ui = step.find("Build UI components")

    assert -1 < build < load_rule < question < build_ui


def test_first_draft_imports_only_existing_files_other_than_the_stylesheet() -> None:
    step = _between(_text(_PLAN), "### Step 2a:", "### Step 2b:")
    load_rule = step.find("**Load rule (every run of Step 2a).**")
    question = step.find('"Add these imports to <stylesheet>? Each file is loaded whole, as it is."')

    for reason in ("(skipped, missing)", "(skipped, same file)", "(skipped, import cycle)"):
        assert load_rule < step.find(reason) < question, reason


def test_first_draft_writes_a_token_only_when_the_app_loads_it() -> None:
    step = _between(_text(_PLAN), "### Step 2a:", "### Step 2b:")
    build_ui = step[step.find("Build UI components") :]

    assert "only when a file the stylesheet imports, or the stylesheet itself, declares `--name`" in build_ui
    assert "including every value from a file the load rule did not add, write the value from the design system's tables" in build_ui


def test_polish_replaces_a_color_only_with_a_token_the_app_loads() -> None:
    text = _text(_POLISH)

    assert "replace the value with `var(--name)` only when the app's stylesheet, or a CSS file it imports, declares `--name`" in text
    assert "report every other finding in one line as unresolved" in text
