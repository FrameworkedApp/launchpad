"""The plugin's README and PRIVACY.md name what leaves the machine.

The agent LaunchPad runs in, and the agent CLI the compound loop runs, send
the prompts and the repository content they read to their provider. The
compound loop's learning step also puts the PRD and the scaffold receipt into
its prompt. The directory-facing README and the privacy statement say so,
and neither claims that what LaunchPad writes never leaves the machine.
"""

from __future__ import annotations

from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2] / "launchpad"
README = PLUGIN / "README.md"
PRIVACY = PLUGIN / "PRIVACY.md"
LEARNING = (
    PLUGIN
    / "scripts"
    / "plugin_default_generators"
    / "infrastructure"
    / "scripts"
    / "compound"
    / "compound-learning.sh.j2"
)

_PRD = "docs/architecture/PRD.md"
_RECEIPT = ".launchpad/scaffold-receipt.json"


def _section(text: str, start: str, end: str) -> str:
    i = text.index(start)
    return text[i : text.index(end, i + len(start))]


def test_the_learning_step_sends_the_prd_and_receipt() -> None:
    """The claim the README and PRIVACY.md make is true of the shipped script."""
    script = LEARNING.read_text(encoding="utf-8")
    assert _PRD in script
    assert _RECEIPT in script
    assert "| ai_run" in script


def test_readme_table_names_the_agent_provider_and_the_learning_inputs() -> None:
    text = README.read_text(encoding="utf-8")
    table = _section(text, "## What it runs, sends and fetches", "## Permission mode")
    rows = [line for line in table.splitlines() if "receive your prompts and the repository content" in line]
    assert len(rows) == 1
    row = rows[0]
    assert "provider" in row
    assert f"`{_PRD}`" in row
    assert f"`{_RECEIPT}`" in row


def test_readme_privacy_does_not_say_files_stay_in_the_repository() -> None:
    privacy = _section(README.read_text(encoding="utf-8"), "## Privacy", "## Limits")
    assert "stay in that repository" not in privacy
    assert "repository content they read to their provider" in privacy


def test_privacy_statement_does_not_say_everything_stays_local() -> None:
    text = PRIVACY.read_text(encoding="utf-8")
    assert "Everything LaunchPad writes stays on your computer" not in text
    third = _section(text, "## Third parties", "## Retention")
    assert f"`{_PRD}`" in third
    assert f"`{_RECEIPT}`" in third


def test_privacy_text_says_which_requests_need_no_credentials() -> None:
    """Public template clones and DNS lookups use no credentials; tag checks never run.

    The template cache fetches each pin by its commit and never resolves tags
    at run time, so neither file may describe `git ls-remote` or `gh api` tag
    checks, or claim that every outside request uses your own credentials.
    """
    privacy = PRIVACY.read_text(encoding="utf-8")
    readme = README.read_text(encoding="utf-8")
    assert "Some requests need no credentials: cloning public templates" in privacy
    assert "`/lp-preflight` looks up with `dig`" in privacy
    for text in (privacy, readme):
        assert "ls-remote" not in text
        assert "only with your own credentials" not in text
    assert "without credentials for public template clones and DNS lookups" in readme


def test_telemetry_text_says_what_can_reach_it() -> None:
    """Telemetry is never uploaded, is ignored by git by default, and the agent can read it."""
    privacy = PRIVACY.read_text(encoding="utf-8")
    readme = README.read_text(encoding="utf-8")
    for text in (privacy, readme):
        assert "never sent anywhere" not in text
        assert "LaunchPad never uploads them" in text
        assert ".harness/.gitignore" in text
    assert "The agent you run can read them like any other file in the repository." in privacy
    assert "the agent you run can read them like any repository file" in readme
    ignore = (
        PLUGIN / "scripts" / "plugin_default_generators" / "infrastructure" / "harness" / "gitignore.j2"
    ).read_text(encoding="utf-8")
    assert ignore.splitlines()[1:] == ["*", "!.gitignore", "!harness.local.md"]
