"""The Claude Code manifest carries the plugin directory's listing links.

The directory listing shows a documentation link, a support link and a
privacy policy link from `.claude-plugin/plugin.json`. The documentation and
privacy links point at the plugin README and `PRIVACY.md` on the `stable`
branch, the one users install; this test checks each URL exactly and that the
file it names exists in this checkout. The support link is the issue tracker.
The Codex manifest carries none of these fields.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

_PLUGIN = Path(__file__).resolve().parents[2] / "launchpad"
_REPO = "https://github.com/FrameworkedApp/launchpad"
_STABLE = f"{_REPO}/blob/stable/plugins/launchpad/"

_LINKS = [
    ("documentationUrl", _STABLE + "README.md", "README.md"),
    ("privacyPolicyUrl", _STABLE + "PRIVACY.md", "PRIVACY.md"),
    ("supportUrl", f"{_REPO}/issues", None),
]


def _manifest(host: str) -> dict[str, object]:
    path = _PLUGIN / host / "plugin.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize(("field", "url", "shipped"), _LINKS)
def test_listing_link(field: str, url: str, shipped: str | None) -> None:
    assert _manifest(".claude-plugin")[field] == url
    if shipped is not None:
        assert (_PLUGIN / shipped).is_file()


def test_codex_manifest_has_no_listing_links() -> None:
    codex = _manifest(".codex-plugin")
    assert not {field for field, _, _ in _LINKS} & codex.keys()


def test_readme_privacy_link_matches_the_manifest() -> None:
    """The listing text and the manifest point at the same privacy statement."""
    readme = (_PLUGIN / "README.md").read_text(encoding="utf-8")
    url = _manifest(".claude-plugin")["privacyPolicyUrl"]
    assert f"[PRIVACY.md]({url})" in readme
    assert "blob/main/plugins/launchpad/PRIVACY.md" not in readme
