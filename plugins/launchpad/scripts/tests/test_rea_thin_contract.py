"""Contract tests for the reference study: the external tool check file.

The check file is the one place that names the optional external tools and
how a command detects them; these tests pin its shape so commands and later
rows can rely on it.
"""

from __future__ import annotations

import re
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
CHECK_FILE = PLUGIN / "skills/lp-step-zero/references/external-tool-check.md"
STEP_ZERO_SKILL = PLUGIN / "skills/lp-step-zero/SKILL.md"

CHECK_PART_HEADINGS = [
    "Config gate",
    "Presence",
    "Readiness",
    "Interactivity",
    "On failure",
]
LOADED_WHEN = (
    "> **Loaded when:** a command needs an external tool that the shell "
    "Step 0 cannot see."
)
ROW_COLUMNS = [
    "Tool",
    "Config key and values",
    "Present when",
    "Ready when",
    "Install line",
    "Step label",
]
VERSION_RE = re.compile(r"\bv?\d+\.\d+(?:\.\d+)?\b|@\d")
PACKAGE_RUNNER_RE = re.compile(r"\b(?:npx|pnpm dlx|pnpx|bunx|yarn dlx|uvx|pipx run)\b")


def _h2_headings(text: str) -> list[str]:
    return [line[3:].strip() for line in text.splitlines() if line.startswith("## ")]


def _table_rows(text: str) -> list[list[str]]:
    rows = []
    for line in text.splitlines():
        if line.startswith("|") and not re.match(r"^\|\s*-", line):
            rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    return rows


def test_contract_check_file_exists_and_opens_with_loaded_when() -> None:
    assert CHECK_FILE.is_file()
    lines = [ln for ln in CHECK_FILE.read_text(encoding="utf-8").splitlines() if ln]
    assert lines[0].startswith("# ")
    assert lines[1] == LOADED_WHEN


def test_contract_check_file_has_five_parts_in_order() -> None:
    headings = _h2_headings(CHECK_FILE.read_text(encoding="utf-8"))
    assert headings[:5] == CHECK_PART_HEADINGS


def test_contract_check_file_is_linked_from_step_zero_skill() -> None:
    skill = STEP_ZERO_SKILL.read_text(encoding="utf-8")
    assert "references/external-tool-check.md" in skill
    assert "external tool check" in skill


def test_contract_check_rows_table_has_six_columns_and_both_rows() -> None:
    rows = _table_rows(CHECK_FILE.read_text(encoding="utf-8"))
    assert rows[0] == ROW_COLUMNS
    tools = [row[0] for row in rows[1:]]
    assert tools[:2] == ["REA", "Browser tool"]
    assert all(len(row) == len(ROW_COLUMNS) for row in rows)


def test_contract_rea_row_has_no_version_and_no_package_runner() -> None:
    rows = _table_rows(CHECK_FILE.read_text(encoding="utf-8"))
    rea_row = next(row for row in rows if row[0] == "REA")
    joined = " | ".join(rea_row)
    assert not VERSION_RE.search(joined), joined
    assert not PACKAGE_RUNNER_RE.search(joined), joined
    assert rea_row[5] == "`Code capture`"
    assert rea_row[2].count("capture_browser_scenario") == 1
