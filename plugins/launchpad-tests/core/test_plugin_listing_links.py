"""The Claude Code manifest carries the plugin directory's listing links.

The directory listing shows a documentation link, a support link and a
privacy policy link from `.claude-plugin/plugin.json`. Each must be https, and
the documentation and privacy links must point at files the plugin ships on
`main`. The Codex manifest has no such fields and is left unchanged.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

import pytest

_PLUGIN = Path(__file__).resolve().parents[2] / "launchpad"
_CLAUDE = _PLUGIN / ".claude-plugin" / "plugin.json"
_BLOB = "https://github.com/FrameworkedApp/launchpad/blob/main/plugins/launchpad/"

_FIELDS = ("documentationUrl", "supportUrl", "privacyPolicyUrl")


def _manifest() -> dict[str, object]:
    return json.loads(_CLAUDE.read_text(encoding="utf-8"))


@pytest.mark.parametrize("field", _FIELDS)
def test_listing_link_is_https(field: str) -> None:
    value = _manifest().get(field)
    assert isinstance(value, str)
    parsed = urlparse(value)
    assert parsed.scheme == "https"
    assert parsed.netloc == "github.com"


@pytest.mark.parametrize(
    ("field", "shipped"),
    [("documentationUrl", "README.md"), ("privacyPolicyUrl", "PRIVACY.md")],
)
def test_listing_link_points_at_a_shipped_file(field: str, shipped: str) -> None:
    assert _manifest()[field] == _BLOB + shipped
    assert (_PLUGIN / shipped).is_file()


def test_support_link_is_the_issue_tracker() -> None:
    assert (
        _manifest()["supportUrl"]
        == "https://github.com/FrameworkedApp/launchpad/issues"
    )
