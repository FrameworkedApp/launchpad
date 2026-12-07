"""plugin-canvas-check.py: the design canvas read-back diff and the PNG move.

The fixtures in fixtures/design_canvas/ are synthetic. They copy only the
shapes the canvases return (Paper's JSX text block, its token list and
the Claude Design artboard file); every id, name and value is invented.
Frame fixtures use the state folder's names (<frame>.source.txt for the
baseline, <frame>.current.txt for the read-back), so formatters leave the
canvas text exactly as a canvas returns it.

AT-2: diff on Paper frames. AT-3: diff on Claude Design frames.
AT-4: validation and caps. AT-5: the png subcommand.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[2] / "launchpad" / "scripts"
_SCRIPT = _SCRIPTS / "plugin-canvas-check.py"
_FIX = Path(__file__).resolve().parent / "fixtures" / "design_canvas"


def _run(
    *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(_SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
        env=env,
        timeout=60,
    )


def _diff(canvas: str, before: Path, after: Path, *extra: str) -> dict:
    r = _run("diff", "--canvas", canvas, str(before), str(after), *extra)
    assert r.returncode == 0, r.stderr
    assert r.stderr == ""
    return json.loads(r.stdout)


def _paper_specimen(before: Path, after: Path, tok_after: Path | None = None) -> dict:
    return _diff(
        "paper",
        before,
        after,
        "--map",
        str(_FIX / "paper-specimen.map.json"),
        "--tokens",
        str(_FIX / "paper-tokens-before.json"),
        str(tok_after or _FIX / "paper-tokens-after.json"),
    )


def _paper_section(before: Path, after: Path, map_file: Path | None = None) -> dict:
    return _diff(
        "paper",
        before,
        after,
        "--map",
        str(map_file or _FIX / "paper-section.map.json"),
        "--tokens",
        str(_FIX / "paper-tokens-before.json"),
        str(_FIX / "paper-tokens-before.json"),
    )


def _key(item: dict) -> tuple[str, str, str]:
    return (item["kind"], item["id"], item.get("property", ""))


def _ignored(result: dict) -> set[tuple[str, str]]:
    return {(entry["id"], entry.get("property", "")) for entry in result["ignored"]}


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


# --- AT-2: Paper -----------------------------------------------------------


def test_paper_untouched_pairs_give_no_items() -> None:
    for before, map_name in (
        ("paper-specimen.source.txt", "paper-specimen.map.json"),
        ("paper-section.source.txt", "paper-section.map.json"),
    ):
        path = _FIX / before
        result = _diff(
            "paper",
            path,
            path,
            "--map",
            str(_FIX / map_name),
            "--tokens",
            str(_FIX / "paper-tokens-before.json"),
            str(_FIX / "paper-tokens-before.json"),
        )
        assert result == {"items": [], "ignored": []}


def test_paper_specimen_read_back() -> None:
    result = _paper_specimen(
        _FIX / "paper-specimen.source.txt", _FIX / "paper-specimen.current.txt"
    )
    assert sorted(result["items"], key=_key) == [
        {
            "kind": "style",
            "id": "color-surface",
            "property": "background-color",
            "was": "#ffffff",
            "now": "#fdfbf7",
            "field": "Core Colors: Surface, Value",
        },
        {
            "kind": "style",
            "id": "font-heading",
            "property": "font-family",
            "was": "Lora",
            "now": "Merriweather",
            "field": "Typography: Heading font",
        },
        {
            "kind": "style",
            "id": "space-24",
            "property": "width",
            "was": "24px",
            "now": "28px",
            "field": "Spacing & Layout: Scale entry 24",
        },
        {
            "kind": "token",
            "id": "color-primary",
            "property": "--color-lp-primary",
            "was": "#3d5a80",
            "now": "#2b4c7e",
            "field": "Core Colors: Primary, Value",
        },
    ]
    assert _ignored(result) == {
        ("color-success", "height"),
        ("size-base", ""),
        ("space-8", "width"),
        ("sample", ""),
    }
    reasons = {e["id"]: e["reason"] for e in result["ignored"]}
    assert "scale entry" in reasons["space-8"]
    assert "label" in reasons["size-base"]
    assert "sample" in reasons["sample"]


def test_paper_specimen_detached_layer_wins_over_its_token(tmp_path: Path) -> None:
    after = (_FIX / "paper-specimen.source.txt").read_text(encoding="utf-8")
    after = after.replace(
        "backgroundColor: 'var(--color-lp-primary)'", "backgroundColor: '#123456'"
    )
    result = _paper_specimen(
        _FIX / "paper-specimen.source.txt", _write(tmp_path, "a.jsx", after)
    )
    assert result["items"] == [
        {
            "kind": "style",
            "id": "color-primary",
            "property": "background-color",
            "was": "#3d5a80",
            "now": "#123456",
            "field": "Core Colors: Primary, Value",
            "token": "--color-lp-primary",
            "binding": "detached",
        }
    ]


def test_paper_specimen_layer_detached_at_its_value_keeps_it(tmp_path: Path) -> None:
    # The swatch keeps its old value as a literal while its former token changes:
    # the layer's own value wins, so nothing changes in DESIGN_SYSTEM.md.
    after = (_FIX / "paper-specimen.source.txt").read_text(encoding="utf-8")
    after = after.replace(
        "backgroundColor: 'var(--color-lp-primary)'", "backgroundColor: '#3D5A80'"
    )
    result = _paper_specimen(
        _FIX / "paper-specimen.source.txt", _write(tmp_path, "a.jsx", after)
    )
    assert [i for i in result["items"] if i["id"] == "color-primary"] == []
    assert ("color-primary", "--color-lp-primary") in _ignored(result)


def test_paper_section_sync_back() -> None:
    result = _paper_section(
        _FIX / "paper-section.source.txt", _FIX / "paper-section.current.txt"
    )
    detached = {"token": "--spacing-lp-16", "binding": "detached"}
    attached = {"token": "--spacing-lp-24", "binding": "attached"}
    expected = [
        {
            "kind": "added",
            "id": "added-1",
            "parent": "e1",
            "after": "e11",
            "tag": "div",
            "text": "See all people",
        },
        {"kind": "moved", "id": "e12", "was": "e1", "now": "e4", "after": "e8"},
        {"kind": "removed", "id": "e7"},
        *[
            {
                "kind": "style",
                "id": "e5",
                "property": f"padding-{side}",
                "was": "16px",
                "now": now,
                **detached,
            }
            for side, now in (
                ("bottom", "0px"),
                ("left", "12px"),
                ("right", "12px"),
                ("top", "0px"),
            )
        ],
        *[
            {
                "kind": "style",
                "id": "e8",
                "property": f"padding-{side}",
                "was": "20px",
                "now": "24px",
                **attached,
            }
            for side in ("bottom", "left", "right", "top")
        ],
        {
            "kind": "style",
            "id": "e10",
            "property": "color",
            "was": "#5a6470",
            "now": "#8a3b12",
        },
        {"kind": "text", "id": "e6", "was": "Avery Stone", "now": "Avery Stone-Hart"},
    ]
    assert sorted(result["items"], key=_key) == sorted(expected, key=_key)
    # The moved layer's own width, height and flex changes follow the move;
    # its new siblings keep their stored widths, so they give no item.
    assert _ignored(result) == {
        ("e12", "width"),
        ("e12", "height"),
        ("e12", "flex-basis"),
        ("e12", "flex-grow"),
        ("e12", "flex-shrink"),
    }
    assert {e["reason"] for e in result["ignored"]} == {"follows the move"}


def test_paper_font_change_prints_the_family_name(tmp_path: Path) -> None:
    after = (_FIX / "paper-section.source.txt").read_text(encoding="utf-8")
    after = after.replace(
        "fontFamily: '\"Nunito-Regular_SemiBold\", \"Nunito\", system-ui, sans-serif',"
        " fontSize: '18px', fontWeight: 600, lineHeight: '24px' }}>\n"
        "              Jordan",
        "fontFamily: '\"Source Serif 4-Regular_SemiBold\", \"Source Serif 4\","
        " \"Times New Roman\", serif', fontSize: '18px', fontWeight: 600,"
        " lineHeight: '24px' }}>\n              Jordan",
    )
    result = _paper_section(
        _FIX / "paper-section.source.txt", _write(tmp_path, "a.jsx", after)
    )
    assert result["items"] == [
        {
            "kind": "style",
            "id": "e9",
            "property": "font-family",
            "was": '"Nunito", system-ui, sans-serif',
            "now": '"Source Serif 4", "Times New Roman", serif',
        }
    ]


def test_paper_weight_change_alone_does_not_report_the_face_name(
    tmp_path: Path,
) -> None:
    after = (_FIX / "paper-section.source.txt").read_text(encoding="utf-8")
    after = after.replace(
        "'\"Nunito-Regular_SemiBold\", \"Nunito\", system-ui, sans-serif',"
        " fontSize: '18px', fontWeight: 600, lineHeight: '24px' }}>\n"
        "              Jordan",
        "'\"Nunito-Regular_Bold\", \"Nunito\", system-ui, sans-serif',"
        " fontSize: '18px', fontWeight: 700, lineHeight: '24px' }}>\n"
        "              Jordan",
    )
    result = _paper_section(
        _FIX / "paper-section.source.txt", _write(tmp_path, "a.jsx", after)
    )
    assert [_key(i) for i in result["items"]] == [("style", "e9", "font-weight")]


def test_paper_renamed_layer_keeps_its_edits() -> None:
    # get_jsx carries node ids, not layer names: the map saved at write time
    # keys every element, so a layer renamed by hand still reads back (e10's
    # color edit sits in its wrapped text layer in the edited fixture).
    result = _paper_section(
        _FIX / "paper-section.source.txt", _FIX / "paper-section.current.txt"
    )
    assert ("style", "e10", "color") in {_key(i) for i in result["items"]}


def test_paper_sibling_reorder_is_a_move(tmp_path: Path) -> None:
    text = (_FIX / "paper-section.source.txt").read_text(encoding="utf-8")
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if 'id="5C-0"' in line)
    end = next(
        i for i in range(start, len(lines)) if lines[i] == "        </div>"
    )
    card = lines[start : end + 1]
    del lines[start : end + 1]
    first = next(i for i, line in enumerate(lines) if 'id="57-0"' in line)
    lines[first:first] = card
    result = _paper_section(
        _FIX / "paper-section.source.txt", _write(tmp_path, "a.jsx", "\n".join(lines))
    )
    assert len(result["items"]) == 1
    assert result["items"][0]["kind"] == "moved"
    assert result["items"][0]["was"] == result["items"][0]["now"] == "e4"
    assert result["items"][0]["after"] is None


# --- AT-3: Claude Design ---------------------------------------------------


def test_claude_design_untouched_pairs_give_no_items() -> None:
    for name in ("cd-specimen.source.txt", "cd-section.source.txt"):
        path = _FIX / name
        assert _diff("claude-design", path, path) == {"items": [], "ignored": []}


def test_claude_design_additions_already_in_the_baseline_are_not_new(
    tmp_path: Path,
) -> None:
    # After a sync the baseline holds the added elements (still without ids): a
    # second read of the same frame proposes nothing, and a further addition is
    # the only new item.
    current = _FIX / "cd-section.current.txt"
    assert _diff("claude-design", current, current) == {"items": [], "ignored": []}
    text = current.read_text(encoding="utf-8")
    anchor = "On call this week</span>"
    assert text.count(anchor) == 1
    again = text.replace(anchor, anchor + "<span>On call next week</span>")
    result = _diff("claude-design", current, _write(tmp_path, "a.html", again))
    assert [(i["kind"], i["text"]) for i in result["items"]] == [
        ("added", "On call next week")
    ]


def test_a_second_spacing_edit_names_the_entry_the_swatch_held(tmp_path: Path) -> None:
    # space-16 was changed to 20 and applied, so the baseline holds 20: the next
    # edit targets Scale entry 20, not the 16 still in the id.
    base = _cd_edit(
        "cd-specimen.source.txt", tmp_path, 'data-lp-id="space-16" style="width: 16px;',
        'data-lp-id="space-16" style="width: 20px;',
    )
    assert [i["field"] for i in base["items"]] == ["Spacing & Layout: Scale entry 16"]
    applied = tmp_path / "a.html"
    text = applied.read_text(encoding="utf-8")
    after = _write(tmp_path, "b.html", text.replace("width: 20px;", "width: 28px;", 1))
    result = _diff("claude-design", applied, after)
    assert [(i["was"], i["now"], i["field"]) for i in result["items"]] == [
        ("20px", "28px", "Spacing & Layout: Scale entry 20")
    ]


def test_claude_design_specimen_read_back() -> None:
    result = _diff(
        "claude-design",
        _FIX / "cd-specimen.source.txt",
        _FIX / "cd-specimen.current.txt",
    )
    assert sorted(result["items"], key=_key) == [
        {
            "kind": "style",
            "id": "color-warning",
            "property": "background-color",
            "was": "#b7791f",
            "now": "#c47a14",
            "field": "Semantic Colors: Warning, Value",
        },
        {
            "kind": "style",
            "id": "radius",
            "property": "border-radius",
            "was": "6px",
            "now": "10px",
            "field": "Spacing & Layout: Radius",
        },
    ]
    # The edited sample (no id) is listed, never applied, so a refresh asks before
    # replacing it; the re-serialized link gives nothing.
    assert result["ignored"] == [{"id": "sample", "reason": "an edit to a sample"}]


def test_claude_design_section_sync_back() -> None:
    result = _diff(
        "claude-design",
        _FIX / "cd-section.source.txt",
        _FIX / "cd-section.current.txt",
    )
    expected = [
        {
            "kind": "added",
            "id": "added-1",
            "parent": "e7",
            "after": "e8",
            "tag": "span",
            "text": "On call this week",
        },
        {
            "kind": "added",
            "id": "added-2",
            "parent": "e1",
            "after": "e10",
            "tag": "a",
            "text": "See all people",
        },
        {"kind": "removed", "id": "e6"},
        *[
            {
                "kind": "style",
                "id": "e4",
                "property": f"padding-{side}",
                "was": "16px",
                "now": now,
            }
            for side, now in (
                ("bottom", "0px"),
                ("left", "10px"),
                ("right", "10px"),
                ("top", "0px"),
            )
        ],
        {
            "kind": "style",
            "id": "e9",
            "property": "color",
            "was": "#5a6470",
            "now": "#8a3b12",
        },
        {"kind": "text", "id": "e5", "was": "Avery Stone", "now": "Avery Lane"},
    ]
    assert sorted(result["items"], key=_key) == sorted(expected, key=_key)
    assert result["ignored"] == []


# --- AT-4: validation and caps ---------------------------------------------

HOSTILE_VALUES = [
    "red; display: none",
    "URL(https://example.test/a.png)",
    "uRl(x)",
    "<b>bold</b>",
    "`whoami`",
    "${HOME}",
    '"12px"',
    "a" * 201,
]


@pytest.mark.parametrize("value", HOSTILE_VALUES)
def test_hostile_style_values_are_ignored(tmp_path: Path, value: str) -> None:
    after = (_FIX / "paper-section.source.txt").read_text(encoding="utf-8")
    escaped = value.replace("\\", "\\\\").replace("'", "\\'")
    after = after.replace(
        "<div id=\"56-0\" style={{ boxSizing: 'border-box',",
        f"<div id=\"56-0\" style={{{{ backgroundColor: '{escaped}', boxSizing: 'border-box',",
    )
    result = _paper_section(
        _FIX / "paper-section.source.txt", _write(tmp_path, "a.jsx", after)
    )
    assert result["items"] == []
    assert _ignored(result) == {("e4", "background-color")}


@pytest.mark.parametrize(
    "declaration",
    ["backgroundImage: 'none'", "on$Click: 'x'", "behavior: 'url(x)'"],
)
def test_unsupported_properties_are_ignored(tmp_path: Path, declaration: str) -> None:
    after = (_FIX / "paper-section.source.txt").read_text(encoding="utf-8")
    after = after.replace(
        "<div id=\"56-0\" style={{ boxSizing: 'border-box',",
        f"<div id=\"56-0\" style={{{{ {declaration}, boxSizing: 'border-box',",
    )
    result = _paper_section(
        _FIX / "paper-section.source.txt", _write(tmp_path, "a.jsx", after)
    )
    assert result["items"] == []
    assert len(result["ignored"]) == 1
    assert result["ignored"][0]["id"] == "e4"


def test_hostile_claude_design_declarations_are_ignored(tmp_path: Path) -> None:
    after = (_FIX / "cd-section.source.txt").read_text(encoding="utf-8")
    after = after.replace(
        '<a data-lp-id="e10" style="color: #2B4C7E;',
        '<a data-lp-id="e10" style="background-image: url(x); color: #2B4C7E;'
        " behavior: x; width: 10px !important;",
    )
    result = _diff(
        "claude-design", _FIX / "cd-section.source.txt", _write(tmp_path, "a.html", after)
    )
    assert result["items"] == []
    assert _ignored(result) == {
        ("e10", "background-image"),
        ("e10", "behavior"),
        ("e10", "width"),
    }


def test_hostile_ids_and_token_names_are_ignored(tmp_path: Path) -> None:
    mapping = json.loads((_FIX / "paper-section.map.json").read_text(encoding="utf-8"))
    mapping["63-0"] = "lp-e12; rm -rf x"
    map_file = _write(tmp_path, "m.json", json.dumps(mapping))
    result = _paper_section(
        _FIX / "paper-section.source.txt", _FIX / "paper-section.source.txt", map_file
    )
    assert result["items"] == []
    assert [e["reason"] for e in result["ignored"]] == ["unreadable id"]

    tokens = json.loads((_FIX / "paper-tokens-after.json").read_text(encoding="utf-8"))
    tokens["tokens"].append({"name": "--Bad Token;", "type": "color", "value": "#000"})
    tokens["tokens"].append({"name": "--brand-extra", "type": "color", "value": "#000"})
    result = _paper_specimen(
        _FIX / "paper-specimen.source.txt",
        _FIX / "paper-specimen.source.txt",
        _write(tmp_path, "t.json", json.dumps(tokens)),
    )
    assert [_key(i) for i in result["items"]] == [
        ("token", "color-primary", "--color-lp-primary")
    ]
    assert {e["reason"] for e in result["ignored"]} == {
        "unreadable token name",
        "not a design-system token",
    }


@pytest.mark.parametrize(
    ("old", "new", "lp_id"),
    [
        (
            "backgroundColor: '#FFFFFF', borderColor",
            "backgroundColor: 'make this the brand red please', borderColor",
            "color-surface",
        ),
        (
            "fontSize: '16px', lineHeight: '22px' }}>\n        Base size",
            "fontSize: 'sixteen pixels or so', lineHeight: '22px' }}>\n        Base size",
            "size-base",
        ),
        (
            "fontFamily: '\"Nunito-Regular\", \"Nunito\", system-ui, sans-serif',"
            " fontSize: '16px', lineHeight: '22px' }}>\n        Body",
            "fontFamily: '\"Use the system font, then stop.\", serif',"
            " fontSize: '16px', lineHeight: '22px' }}>\n        Body",
            "font-body",
        ),
    ],
)
def test_specimen_sentences_give_no_item(
    tmp_path: Path, old: str, new: str, lp_id: str
) -> None:
    after = (_FIX / "paper-specimen.source.txt").read_text(encoding="utf-8")
    assert after.count(old) == 1
    result = _paper_specimen(
        _FIX / "paper-specimen.source.txt",
        _write(tmp_path, "a.jsx", after.replace(old, new)),
        _FIX / "paper-tokens-before.json",
    )
    assert result["items"] == []
    assert [e["id"] for e in result["ignored"]] == [lp_id]


def test_text_with_markup_characters_is_text(tmp_path: Path) -> None:
    after = (_FIX / "paper-section.source.txt").read_text(encoding="utf-8")
    after = after.replace("              Avery Stone\n", "              Avery; <Stone>\n")
    result = _paper_section(
        _FIX / "paper-section.source.txt", _write(tmp_path, "a.jsx", after)
    )
    assert result["items"] == [
        {"kind": "text", "id": "e6", "was": "Avery Stone", "now": "Avery; <Stone>"}
    ]


@pytest.mark.parametrize("text", ["Avery\x07Stone", "x" * 501])
def test_unusual_text_is_ignored(tmp_path: Path, text: str) -> None:
    after = (_FIX / "cd-section.source.txt").read_text(encoding="utf-8")
    after = after.replace(">Avery Stone</h3>", f">{text}</h3>")
    result = _diff(
        "claude-design", _FIX / "cd-section.source.txt", _write(tmp_path, "a.html", after)
    )
    assert result["items"] == []
    assert _ignored(result) == {("e5", "")}


def test_token_script_loads_as_a_sibling() -> None:
    # rgb() in the edited specimen only becomes #c47a14 through parse_color
    # of plugin-design-tokens.py, loaded beside this script.
    result = _diff(
        "claude-design",
        _FIX / "cd-specimen.source.txt",
        _FIX / "cd-specimen.current.txt",
    )
    assert "#c47a14" in {i["now"] for i in result["items"]}


def _big_jsx(elements: int, pad: int) -> str:
    style = (
        "{{ boxSizing: 'border-box', color: '#222A33', fontFamily: '\"Nunito\", "
        + ", ".join(["serif"] * pad)
        + "', width: '10px' }}"
    )
    lines = ["(", f'    <div id="0-0" style={style}>']
    lines += [f'      <div id="{n:x}-1" style={style} />' for n in range(1, elements)]
    lines += ["    </div>", "  )"]
    return "\n".join(lines) + "\n"


def test_input_at_the_cap_finishes_quickly(tmp_path: Path) -> None:
    text = _big_jsx(2000, 120)
    assert 1_500_000 < len(text.encode()) <= 2 * 1024 * 1024
    path = _write(tmp_path, "big.jsx", text)
    map_file = _write(tmp_path, "m.json", json.dumps({"0-0": "lp-e1"}))
    start = time.monotonic()
    r = _run("diff", "--canvas", "paper", str(path), str(path), "--map", str(map_file))
    assert r.returncode == 0, r.stderr
    assert time.monotonic() - start < 10


def test_input_over_the_caps_exits_1(tmp_path: Path) -> None:
    map_file = _write(tmp_path, "m.json", json.dumps({"0-0": "lp-e1"}))
    too_many = _write(tmp_path, "many.jsx", _big_jsx(2001, 1))
    too_big = _write(tmp_path, "big.jsx", _big_jsx(10, 1) + " " * (2 * 1024 * 1024))
    for path in (too_many, too_big):
        r = _run("diff", "--canvas", "paper", str(path), str(path), "--map", str(map_file))
        assert r.returncode == 1
        assert r.stdout == ""
        assert len(r.stderr.strip().splitlines()) == 1


@pytest.mark.parametrize(
    "text",
    [
        "(\n    <div id=\"1-0\" style={{ width: '1px' }}>\n  )\n",
        "(\n    </div>\n  )\n",
        "(\n    <div id=\"1-0\" style={{ width '1px' }} />\n  )\n",
        "(\n    <div id=\"1-0\" style={{ width: '1px }} />\n  )\n",
        "(\n    <div id=1-0 />\n  )\n",
    ],
)
def test_unreadable_paper_text_exits_1(tmp_path: Path, text: str) -> None:
    path = _write(tmp_path, "bad.jsx", text)
    map_file = _write(tmp_path, "m.json", json.dumps({"1-0": "lp-e1"}))
    r = _run("diff", "--canvas", "paper", str(path), str(path), "--map", str(map_file))
    assert r.returncode == 1
    assert len(r.stderr.strip().splitlines()) == 1


def test_bad_arguments_exit_1_with_one_line(tmp_path: Path) -> None:
    for args in (
        ("diff", "--canvas", "figma", "a", "b"),
        ("diff", "--canvas", "paper", str(_FIX / "paper-section.source.txt"),
         str(_FIX / "paper-section.source.txt")),
        ("nope",),
    ):
        r = _run(*args)
        assert r.returncode == 1
        assert len(r.stderr.strip().splitlines()) == 1


# --- AT-5: png -------------------------------------------------------------

_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _png_env(tmp_path: Path) -> tuple[dict[str, str], Path, Path]:
    home = tmp_path / "home"
    downloads = home / "Downloads"
    downloads.mkdir(parents=True)
    out = tmp_path / "artifacts"
    out.mkdir()
    env = {**os.environ, "HOME": str(home)}
    return env, downloads, out


def test_png_moves_a_fresh_file(tmp_path: Path) -> None:
    env, downloads, out = _png_env(tmp_path)
    (downloads / "team _ desktop.png").write_bytes(_PNG)
    r = _run("png", "--section", "team", "--out", str(out), env=env)
    assert r.returncode == 0, r.stderr
    assert (out / "team-canvas.png").read_bytes() == _PNG
    assert not (downloads / "team _ desktop.png").exists()
    assert json.loads(r.stdout) == {"png": str(out / "team-canvas.png")}


def _refused(tmp_path: Path, prepare, section: str = "team") -> None:
    env, downloads, out = _png_env(tmp_path)
    prepare(downloads / "team _ desktop.png", tmp_path)
    r = _run("png", "--section", section, "--out", str(out), env=env)
    assert r.returncode == 1
    assert len(r.stderr.strip().splitlines()) == 1
    assert not (out / f"{section}-canvas.png").exists()


def test_png_refuses_a_symlink(tmp_path: Path) -> None:
    def prepare(path: Path, root: Path) -> None:
        target = root / "real.png"
        target.write_bytes(_PNG)
        path.symlink_to(target)

    _refused(tmp_path, prepare)


def test_png_refuses_an_old_file(tmp_path: Path) -> None:
    def prepare(path: Path, root: Path) -> None:
        path.write_bytes(_PNG)
        old = time.time() - 300
        os.utime(path, (old, old))

    _refused(tmp_path, prepare)


def test_png_refuses_a_non_png(tmp_path: Path) -> None:
    _refused(tmp_path, lambda path, root: path.write_bytes(b"GIF89a" + b"\x00" * 64))


def test_png_refuses_an_oversize_file(tmp_path: Path) -> None:
    def prepare(path: Path, root: Path) -> None:
        with path.open("wb") as handle:
            handle.write(_PNG)
            handle.truncate(20 * 1024 * 1024 + 1)

    _refused(tmp_path, prepare)


def test_png_refuses_a_bad_section_name(tmp_path: Path) -> None:
    def prepare(path: Path, root: Path) -> None:
        (path.parent / "../x _ desktop.png").write_bytes(_PNG)

    _refused(tmp_path, prepare, section="../x")
    _refused(tmp_path / "b", lambda path, root: None, section="Team Page")


def test_png_missing_file_exits_1(tmp_path: Path) -> None:
    _refused(tmp_path, lambda path, root: None)


# --- Review fixes: bounds, error paths and the remaining branches ----------


def _cd_edit(fixture: str, tmp_path: Path, old: str, new: str) -> dict:
    text = (_FIX / fixture).read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    return _diff(
        "claude-design", _FIX / fixture, _write(tmp_path, "a.html", text.replace(old, new))
    )


def _cd_section(tmp_path: Path, old: str, new: str) -> dict:
    return _cd_edit("cd-section.source.txt", tmp_path, old, new)


def _cd_specimen(tmp_path: Path, old: str, new: str) -> dict:
    return _cd_edit("cd-specimen.source.txt", tmp_path, old, new)


def _fails(*args: str, env: dict[str, str] | None = None) -> str:
    r = _run(*args, env=env)
    assert r.returncode == 1
    assert r.stdout == ""
    lines = r.stderr.strip().splitlines()
    assert len(lines) == 1
    return lines[0]


def test_unmatched_artboard_tags_at_the_cap_finish_quickly(tmp_path: Path) -> None:
    # Unmatched end tags against a deep stack of skipped elements: each end
    # tag must not scan the stack.
    deep = "<head>" + "<i>" * 19_000 + "</b>" * 400_000 + "</head>"
    body = '<div data-lp-id="e1" style="color: #000000;">x</div>'
    hostile = _write(tmp_path, "h.html", deep + body)
    assert 1_500_000 < hostile.stat().st_size <= 2 * 1024 * 1024
    start = time.monotonic()
    result = _diff("claude-design", _write(tmp_path, "b.html", body), hostile)
    assert time.monotonic() - start < 10
    assert result == {"items": [], "ignored": []}
    too_many = _write(tmp_path, "t.html", "<head>" + "<i>" * 20_001)
    assert "tags" in _fails("diff", "--canvas", "claude-design", str(too_many), str(too_many))


def test_many_ignored_entries_finish_quickly_and_are_capped(tmp_path: Path) -> None:
    letters = "abcdefghijklmnopqrstuvwxyz"
    names = iter(
        "zz" + a + b + c + d for a in letters for b in letters for c in letters for d in letters
    )
    base = "".join(f'<div data-lp-id="e{n}">t</div>' for n in range(1, 2001))
    cur = "".join(
        f'<div data-lp-id="e{n}" style="'
        + ";".join(f"{next(names)}:1" for _ in range(100))
        + '">t</div>'
        for n in range(1, 2001)
    )
    start = time.monotonic()
    result = _diff(
        "claude-design", _write(tmp_path, "b.html", base), _write(tmp_path, "c.html", cur)
    )
    assert time.monotonic() - start < 10
    assert result["items"] == []
    assert len(result["ignored"]) == 201
    assert result["ignored"][-1] == {"id": "more", "reason": "199800 more not listed"}


@pytest.mark.parametrize(
    "value",
    ['Lora", x(y), "b', '"Lora", url(x)', "Lora $(x)"],
)
def test_font_families_with_code_are_ignored(tmp_path: Path, value: str) -> None:
    escaped = value.replace('"', "&quot;")
    result = _cd_section(
        tmp_path,
        "font-family: Lora, Georgia, serif;",
        f"font-family: {escaped};",
    )
    assert result["items"] == []
    assert _ignored(result) == {("e2", "font-family")}


def test_quoted_font_stacks_are_accepted(tmp_path: Path) -> None:
    result = _cd_section(
        tmp_path,
        "font-family: Lora, Georgia, serif;",
        "font-family: 'Source Serif 4', &quot;Georgia&quot;, serif;",
    )
    assert [_key(i) for i in result["items"]] == [("style", "e2", "font-family")]
    assert result["items"][0]["now"] == "'Source Serif 4', \"Georgia\", serif"


@pytest.mark.parametrize(
    "text",
    [
        "\u202eAvery Stone",
        "Avery\u200bStone",
        "Avery\U000e0041Stone",
        "A\ue000B",
        "Avery\u200d\u200dStone",
        "\u200dAvery Stone",
        "Avery \u200dStone",
    ],
)
def test_invisible_and_bidi_characters_are_ignored(tmp_path: Path, text: str) -> None:
    result = _cd_section(tmp_path, ">Avery Stone</h3>", f">{text}</h3>")
    assert result["items"] == []
    assert _ignored(result) == {("e5", "")}


def test_an_earlier_value_that_would_not_pass_is_not_shown(tmp_path: Path) -> None:
    source = (_FIX / "cd-section.source.txt").read_text(encoding="utf-8")
    before = source.replace(">Avery Stone</h3>", ">Avery\u202eStone</h3>").replace(
        "color: #2B4C7E;", "color: url(x);"
    )
    after = source.replace(">Avery Stone</h3>", ">Avery Lane</h3>").replace(
        "color: #2B4C7E;", "color: #112233;"
    )
    result = _diff(
        "claude-design", _write(tmp_path, "b.html", before), _write(tmp_path, "a.html", after)
    )
    hidden = "(not shown: not accepted)"
    assert sorted(result["items"], key=_key) == [
        {"kind": "style", "id": "e10", "property": "color", "was": hidden, "now": "#112233"},
        {"kind": "text", "id": "e5", "was": hidden, "now": "Avery Lane"},
    ]


def test_claude_design_specimen_structure_edits_are_ignored(tmp_path: Path) -> None:
    swatch = '<div data-lp-id="color-warning" style="width: 96px; height: 64px; border-radius: 6px; background-color: #B7791F;"></div>'
    removed = _cd_specimen(tmp_path, swatch, "")
    assert removed["items"] == []
    assert [e["reason"] for e in removed["ignored"]] == ["removed from the canvas"]
    copied = _cd_specimen(tmp_path, swatch, swatch + swatch)
    assert copied["items"] == []
    assert [e["reason"] for e in copied["ignored"]] == ["an added element"]
    text = (_FIX / "cd-specimen.source.txt").read_text(encoding="utf-8")
    radius = text[text.index('  <div data-lp-id="radius"') : text.index("#E9EDF2;\"></div>\n") + 16]
    primary = 'border-radius: 6px; background-color: #3D5A80;"></div>'
    assert text.count(primary) == 1
    nested = text.replace(radius, "").replace(
        primary, primary[:-6] + radius.strip() + "</div>"
    )
    moved = _diff(
        "claude-design",
        _FIX / "cd-specimen.source.txt",
        _write(tmp_path, "m.html", nested),
    )
    assert moved["items"] == []
    assert "moved on the canvas" in [e["reason"] for e in moved["ignored"]]


def test_a_new_wrapper_around_existing_elements_is_not_applied(tmp_path: Path) -> None:
    # Wrapping tracked elements in a new element would move them; as one added
    # element it would lose them, so the whole edit is left on the canvas.
    text = (_FIX / "cd-section.source.txt").read_text(encoding="utf-8")
    start = text.index('      <h3 data-lp-id="e5"')
    end = text.index("</p>", start) + len("</p>")
    wrapped = text[:start] + '<div style="padding: 4px;">' + text[start:end] + "</div>" + text[end:]
    result = _diff(
        "claude-design", _FIX / "cd-section.source.txt", _write(tmp_path, "a.html", wrapped)
    )
    assert result["items"] == []
    assert result["ignored"] == [
        {"id": "e5", "reason": "a new element around existing elements"}
    ]


def test_a_tag_change_and_an_element_outside_the_section_are_reported(
    tmp_path: Path,
) -> None:
    # Neither can be applied, but both are hand edits: they must show as ignored
    # entries so a refresh asks before replacing the frame.
    retagged = _cd_section(
        tmp_path,
        '<p data-lp-id="e6" style="margin: 0px; color: #5A6470; font-size: 14px; '
        'line-height: 20px;">Product lead</p>',
        '<h1 data-lp-id="e6" style="margin: 0px; color: #5A6470; font-size: 14px; '
        'line-height: 20px;">Product lead</h1>',
    )
    assert retagged == {
        "items": [],
        "ignored": [{"id": "e6", "reason": "its element type changed on the canvas"}],
    }
    beside = _cd_section(
        tmp_path, "</section>\n</x-dc>", '</section>\n<p style="color: #222A33;">Beside</p>\n</x-dc>'
    )
    assert beside == {
        "items": [],
        "ignored": [{"id": "outside", "reason": "an element added outside the section"}],
    }


def test_an_existing_wrapper_around_the_section_is_not_new(tmp_path: Path) -> None:
    # A wrapper already in the baseline stays known when an element inside the
    # section changes: only the text edit is reported.
    text = (_FIX / "cd-section.source.txt").read_text(encoding="utf-8")
    text = text.replace("<x-dc>\n<helmet>", "<x-dc>\n<div class=\"board\">\n<helmet>", 1)
    text = text.replace("</section>\n</x-dc>", "</section>\n</div>\n</x-dc>", 1)
    assert text.count('<div class="board">') == 1 and text.count("</div>\n</x-dc>") == 1
    before = _write(tmp_path, "b.html", text)
    after = _write(tmp_path, "a.html", text.replace("Avery Stone", "Avery Lane", 1))
    result = _diff("claude-design", before, after)
    assert result == {
        "items": [{"kind": "text", "id": "e5", "was": "Avery Stone", "now": "Avery Lane"}],
        "ignored": [],
    }


def test_a_fresh_id_and_a_specimen_reorder_are_listed(tmp_path: Path) -> None:
    # Neither is applied; both are listed so a refresh asks before replacing them.
    fresh = _cd_section(
        tmp_path,
        '  <a data-lp-id="e10"',
        '  <p data-lp-id="e99" style="color: #222A33;">New line</p>\n  <a data-lp-id="e10"',
    )
    assert fresh == {
        "items": [],
        "ignored": [{"id": "e99", "reason": "an element with an id the frame did not have"}],
    }
    space_8 = '    <div data-lp-id="space-8" style="width: 8px; height: 20px; background-color: #3D5A80;"></div>\n'
    space_16 = '    <div data-lp-id="space-16" style="width: 16px; height: 20px; background-color: #3D5A80;"></div>\n'
    swapped = _cd_specimen(tmp_path, space_8 + space_16, space_16 + space_8)
    assert swapped["items"] == []
    assert [(e["id"], e["reason"]) for e in swapped["ignored"]] == [
        ("space-16", "moved on the canvas")
    ]


def test_a_child_of_a_fresh_id_is_not_an_added_item(tmp_path: Path) -> None:
    # The code has no element for the fresh id, so nothing inside it can be placed.
    result = _cd_section(
        tmp_path,
        '  <a data-lp-id="e10"',
        '  <p data-lp-id="e99" style="color: #222A33;"><span>x</span> hi</p>\n'
        '  <a data-lp-id="e10"',
    )
    assert result == {
        "items": [],
        "ignored": [{"id": "e99", "reason": "an element with an id the frame did not have"}],
    }


def test_a_token_with_no_layer_on_the_specimen_is_not_read_back(tmp_path: Path) -> None:
    # A source-owned field is drawn without an id; a change to a token of that name
    # must not reach DESIGN_SYSTEM.md.
    before = json.loads((_FIX / "paper-tokens-before.json").read_text(encoding="utf-8"))
    before["tokens"].append({"name": "--color-lp-accent", "type": "color", "value": "#AA5500"})
    after = json.loads(json.dumps(before))
    after["tokens"][-1]["value"] = "#00AA55"
    source = _FIX / "paper-specimen.source.txt"
    result = _diff(
        "paper",
        source,
        source,
        "--map",
        str(_FIX / "paper-specimen.map.json"),
        "--tokens",
        str(_write(tmp_path, "b.json", json.dumps(before))),
        str(_write(tmp_path, "a.json", json.dumps(after))),
    )
    assert result == {
        "items": [],
        "ignored": [
            {
                "id": "color-accent",
                "reason": "no layer for this token on the specimen",
                "property": "--color-lp-accent",
            }
        ],
    }


def test_a_removed_card_is_one_item(tmp_path: Path) -> None:
    text = (_FIX / "cd-section.source.txt").read_text(encoding="utf-8")
    start = text.index('    <article data-lp-id="e7"')
    end = text.index("</article>", start) + len("</article>\n")
    result = _diff(
        "claude-design",
        _FIX / "cd-section.source.txt",
        _write(tmp_path, "a.html", text[:start] + text[end:]),
    )
    assert result["items"] == [{"kind": "removed", "id": "e7"}]


def test_reorders_name_the_sibling_before(tmp_path: Path) -> None:
    text = (_FIX / "cd-section.source.txt").read_text(encoding="utf-8")
    h2 = text[text.index("  <h2 ") : text.index("</h2>\n") + len("</h2>\n")]
    link = text[text.index("  <a data-lp-id") : text.index("</a>\n") + len("</a>\n")]
    swapped = text.replace(h2, "@@H2@@").replace(link, h2).replace("@@H2@@", link)
    result = _diff(
        "claude-design", _FIX / "cd-section.source.txt", _write(tmp_path, "a.html", swapped)
    )
    assert result == {
        "items": [
            {"kind": "moved", "id": "e10", "was": "e1", "now": "e1", "after": None},
            {"kind": "moved", "id": "e3", "was": "e1", "now": "e1", "after": "e10"},
        ],
        "ignored": [],
    }


def test_claude_design_hostile_ids_are_ignored(tmp_path: Path) -> None:
    result = _cd_section(tmp_path, 'data-lp-id="e6"', 'data-lp-id="e6; rm -rf x"')
    assert {e["reason"] for e in result["ignored"]} == {"unreadable id"}
    assert [i["kind"] for i in result["items"]] == ["removed"]


def test_shorthands_compare_with_their_longhands(tmp_path: Path) -> None:
    edited = _cd_section(
        tmp_path,
        "border-radius: 8px;\">\n      <h3 data-lp-id=\"e5\"",
        "border-radius: 8px; border: 1px solid #C9CED6; flex: 1;\">\n      <h3 data-lp-id=\"e5\"",
    )
    assert sorted(_key(i) for i in edited["items"]) == [
        ("style", "e4", "border-color"),
        ("style", "e4", "border-style"),
        ("style", "e4", "border-width"),
        ("style", "e4", "flex-basis"),
        ("style", "e4", "flex-grow"),
        ("style", "e4", "flex-shrink"),
    ]
    assert {i["now"] for i in edited["items"]} >= {"#c9ced6", "solid", "1px", "0%"}


@pytest.mark.parametrize(
    ("files", "args", "message"),
    [
        ({"b": "<p>x</p>"}, ("claude-design", "b", "b"), "no LaunchPad ids"),
        (
            {"b": '<p data-lp-id="e1">x</p><p data-lp-id="radius">y</p>'},
            ("claude-design", "b", "b"),
            "mixes section and specimen",
        ),
        ({"b": '<p data-lp-id="e1">x</p>', "m": "{}"}, ("claude-design", "b", "b", "--map", "m"), "only for paper"),
        (
            {"b": '<p data-lp-id="e1">x</p>', "t": "[]"},
            ("claude-design", "b", "b", "--tokens", "t", "t"),
            "only for paper",
        ),
        ({"b": '<p data-lp-id="e1">x</p>'}, ("claude-design", "b", "gone"), "cannot read"),
    ],
)
def test_diff_error_paths_exit_1(
    tmp_path: Path, files: dict[str, str], args: tuple[str, ...], message: str
) -> None:
    for name, text in files.items():
        _write(tmp_path, name, text)
    canvas, *rest = args
    paths = [str(tmp_path / a) if (tmp_path / a).exists() or a == "gone" else a for a in rest]
    assert message in _fails("diff", "--canvas", canvas, *paths)


_GOOD_MAP = (_FIX / "paper-section.map.json").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("map_text", "tokens_text", "message"),
    [
        ("not json", "[]", "m.json is not JSON"),
        ("[1, 2]", "[]", "unreadable node map"),
        ('{"56-0": 3}', "[]", "unreadable node map"),
        ("[" * 100_000 + "]" * 100_000, "[]", "m.json is not JSON"),
        (_GOOD_MAP, "not json", "t.json is not JSON"),
        (_GOOD_MAP, '{"tokens": 3}', "unreadable token list"),
        (_GOOD_MAP, '[{"name": 3, "value": "#000"}]', "unreadable token list"),
        (_GOOD_MAP, '[{"name": "--a", "value": [1]}]', "unreadable token list"),
        (
            _GOOD_MAP,
            json.dumps([{"name": f"--t-{n}", "value": "1"} for n in range(2001)]),
            "unreadable token list",
        ),
    ],
)
def test_bad_map_and_token_files_exit_1(
    tmp_path: Path, map_text: str, tokens_text: str, message: str
) -> None:
    jsx = str(_FIX / "paper-section.source.txt")
    m = _write(tmp_path, "m.json", map_text)
    t = _write(tmp_path, "t.json", tokens_text)
    line = _fails(
        "diff", "--canvas", "paper", jsx, jsx, "--map", str(m), "--tokens", str(t), str(t)
    )
    assert message in line


def test_a_folder_is_not_read_as_a_frame(tmp_path: Path) -> None:
    folder = tmp_path / "dir"
    folder.mkdir()
    assert "regular file" in _fails(
        "diff", "--canvas", "claude-design", str(folder), str(folder)
    )


def test_png_refuses_a_future_file_and_a_missing_out_folder(tmp_path: Path) -> None:
    def future(path: Path, root: Path) -> None:
        path.write_bytes(_PNG)
        later = time.time() + 600
        os.utime(path, (later, later))

    _refused(tmp_path, future)
    env, downloads, out = _png_env(tmp_path / "b")
    (downloads / "team _ desktop.png").write_bytes(_PNG)
    assert "--out is not a folder" in _fails(
        "png", "--section", "team", "--out", str(out / "missing"), env=env
    )
    assert (downloads / "team _ desktop.png").exists()


def test_a_stray_end_tag_changes_nothing(tmp_path: Path) -> None:
    result = _cd_section(
        tmp_path,
        '      <h3 data-lp-id="e5"',
        '      </b></span><h3 data-lp-id="e5"',
    )
    assert result == {"items": [], "ignored": []}


@pytest.mark.skipif(os.geteuid() == 0, reason="folder permissions do not bind root")
def test_png_reports_a_failed_save_and_a_failed_removal(tmp_path: Path) -> None:
    env, downloads, out = _png_env(tmp_path)
    source = downloads / "team _ desktop.png"
    source.write_bytes(_PNG)
    out.chmod(0o500)
    try:
        assert "could not be saved" in _fails("png", "--section", "team", "--out", str(out), env=env)
    finally:
        out.chmod(0o700)
    assert source.exists()
    downloads.chmod(0o500)
    try:
        assert "still in Downloads" in _fails("png", "--section", "team", "--out", str(out), env=env)
    finally:
        downloads.chmod(0o700)
    assert (out / "team-canvas.png").read_bytes() == _PNG


def test_png_refuses_a_fifo_without_hanging(tmp_path: Path) -> None:
    _refused(tmp_path, lambda path, root: os.mkfifo(path))


@pytest.mark.parametrize(
    "tail", [">" * 500_000 + "<a " * 500_000, "<!--" * 500_000, "<a b='" * 300_000]
)
def test_an_unclosed_artboard_tail_exits_1_quickly(tmp_path: Path, tail: str) -> None:
    body = '<div data-lp-id="e1" style="color: #000000;">x</div>'
    hostile = _write(tmp_path, "h.html", body + tail)
    assert hostile.stat().st_size <= 2 * 1024 * 1024
    start = time.monotonic()
    assert "does not end with a tag" in _fails(
        "diff", "--canvas", "claude-design", str(hostile), str(hostile)
    )
    assert time.monotonic() - start < 10


@pytest.mark.parametrize(
    ("tail", "message"),
    [
        ("<!--a>" * 300_000, "unclosed comment"),
        ("<!-- x ->" * 200_000, "unclosed comment"),
        ("<![if x>" * 200_000, "<![ or <?"),
        ("<?x>" * 400_000, "<![ or <?"),
        ("<![<![ x >", "<![ or <?"),
        ("<!-- a -- >", "unclosed comment"),
    ],
)
def test_markup_html_parser_cannot_finish_quickly_exits_1(
    tmp_path: Path, tail: str, message: str
) -> None:
    body = '<div data-lp-id="e1" style="color: #000000;">x</div>'
    hostile = _write(tmp_path, "h.html", body + tail)
    assert hostile.stat().st_size <= 2 * 1024 * 1024
    start = time.monotonic()
    assert message in _fails("diff", "--canvas", "claude-design", str(hostile), str(hostile))
    assert time.monotonic() - start < 10


def test_closed_comments_and_a_mismatched_tag_change_nothing(tmp_path: Path) -> None:
    # The missing </p> is closed by </article>, as a browser would close it.
    result = _cd_section(
        tmp_path,
        "Product lead</p>",
        "Product lead<!-- a note -->",
    )
    assert result == {"items": [], "ignored": []}


def test_zero_width_joiners_are_text(tmp_path: Path) -> None:
    result = _cd_section(tmp_path, ">Avery Stone</h3>", ">Avery\u200dStone</h3>")
    assert result["items"] == [
        {"kind": "text", "id": "e5", "was": "Avery Stone", "now": "Avery\u200dStone"}
    ]
