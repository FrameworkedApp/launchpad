"""LaunchPad's public text names only the agents it supports.

LaunchPad supports Claude Code and Codex. The compound loop refuses
`"tool": "gemini"`, so no user-facing document may describe Gemini CLI as an
option, a bridge or a future plan. The environment scrubber's `GEMINI_*`
pattern in lib.sh is code, not a claim, and is not checked here.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]

_PUBLIC_TEXT = (
    "plugins/launchpad/README.md",
    "plugins/launchpad/PRIVACY.md",
    "AGENTS.md",
    "docs/guides/HOW_IT_WORKS.md",
    "SECURITY.md",
    "ROADMAP.md",
)


@pytest.mark.parametrize("rel", _PUBLIC_TEXT)
def test_public_text_does_not_mention_gemini(rel: str) -> None:
    text = (REPO / rel).read_text(encoding="utf-8")
    hits = [
        f"{rel}:{n}: {line.strip()}"
        for n, line in enumerate(text.splitlines(), start=1)
        if re.search("gemini", line, re.IGNORECASE)
    ]
    assert hits == []


def test_agents_md_names_the_supported_agents() -> None:
    text = (REPO / "AGENTS.md").read_text(encoding="utf-8")
    assert (
        "LaunchPad supports Claude Code and Codex. Other agent CLIs are not supported."
        in text
    )
