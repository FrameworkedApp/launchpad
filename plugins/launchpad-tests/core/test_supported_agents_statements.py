"""LaunchPad's public documentation names only the agents it supports.

LaunchPad supports Claude Code and Codex, and the compound loop refuses any
other tool. The documents checked here (the root README, SECURITY.md,
ROADMAP.md and AGENTS.md, the guides and architecture docs, and every Markdown
file the plugin ships) must not mention Gemini CLI, and AGENTS.md must not
offer a way to run LaunchPad's workflows from other CLIs. The changelog, the
release notes and the backlog record history and are not checked.
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]


def _public_docs() -> list[str]:
    paths = [
        REPO_ROOT / name
        for name in ("README.md", "SECURITY.md", "ROADMAP.md", "AGENTS.md")
    ]
    paths += sorted((REPO_ROOT / "docs" / "guides").glob("*.md"))
    paths += sorted((REPO_ROOT / "docs" / "architecture").glob("*.md"))
    paths += sorted((REPO_ROOT / "plugins" / "launchpad").rglob("*.md"))
    return [str(p.relative_to(REPO_ROOT)) for p in paths]


_PUBLIC_DOCS = _public_docs()


def test_the_public_docs_are_found() -> None:
    for rel in ("plugins/launchpad/README.md", "docs/guides/HOW_IT_WORKS.md"):
        assert rel in _PUBLIC_DOCS
    assert len(_PUBLIC_DOCS) > 100


@pytest.mark.parametrize("rel", _PUBLIC_DOCS)
def test_public_text_does_not_mention_gemini(rel: str) -> None:
    text = (REPO_ROOT / rel).read_text(encoding="utf-8")
    hits = [
        f"{rel}:{n}: {line.strip()}"
        for n, line in enumerate(text.splitlines(), start=1)
        if "gemini" in line.lower()
    ]
    assert not hits, "Gemini CLI is not supported:\n" + "\n".join(hits)


def test_agents_md_names_the_supported_agents() -> None:
    text = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert (
        "LaunchPad supports Claude Code and Codex. Other agent CLIs are not supported."
        in text
    )
    for phrase in (
        "In other CLIs",
        "use the bridge",
        "Tools without a LaunchPad plugin",
    ):
        assert phrase not in text, f"AGENTS.md still offers other CLIs: {phrase}"


def test_plugin_readme_says_where_launchpad_runs() -> None:
    """The listing text names the supported hosts and the unsupported surfaces."""
    text = (REPO_ROOT / "plugins/launchpad/README.md").read_text(encoding="utf-8")
    head = text[: text.index("## Install and first run")]
    assert "LaunchPad is a plugin for Claude Code and Codex" in head
    assert (
        "Supported in Claude Code (the terminal, the IDE extensions and the desktop app's Code tab) and in Codex."
        in head
    )
    assert "may also offer it in Claude chat and Cowork, including on mobile" in head
    assert "LaunchPad is not tested or supported there" in head
    assert "in chat its agents and scripts do not run" in head
    assert "is a Claude Code plugin" not in head
