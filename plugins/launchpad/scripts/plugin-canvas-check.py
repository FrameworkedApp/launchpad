#!/usr/bin/env python3
"""Read a design canvas frame back against its baseline, and move Paper's PNG.

Used by /lp-design-canvas. Two subcommands; each prints JSON to stdout and
exits 0, or prints one line to stderr and exits 1.

  diff --canvas paper|claude-design BASELINE CURRENT [--map FILE]
       [--tokens BEFORE AFTER]
      Compare one frame's saved baseline with its current state and print
      {"items": [...], "ignored": [...]}. Paper frames are the JSX text of
      get_jsx, keyed by node id through --map ({node id: layer name}, from
      write_html); --tokens takes the get_tokens lists. Claude Design frames
      are artboard files, keyed by data-lp-id. A frame whose ids are e1 to eN
      is a section; any other set of ids is the design system specimen.
  png --section NAME --out DIR
      Move "<NAME> _ desktop.png" from the user's Downloads folder to
      DIR/<NAME>-canvas.png.

Canvas contents are data: every value is validated before it becomes an
item, and anything unusual goes to "ignored" with a reason. Standard
library only; colors use parse_color of the sibling plugin-design-tokens.py.
The shared conventions are in
skills/lp-frontend-design/references/design-canvas.md.
"""

from __future__ import annotations

import argparse
import bisect
import errno
import functools
import html
import importlib.util
import json
import os
import re
import stat
import sys
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, NoReturn

MAX_BYTES = 2 * 1024 * 1024
MAX_ELEMENTS = 2000
MAX_TAGS = 10 * MAX_ELEMENTS
MAX_IGNORED = 200
MAX_PNG = 20 * 1024 * 1024
PNG_AGE_SECONDS = 120
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

LP_ID = re.compile(r"[a-z0-9-]{1,40}")
TOKEN_NAME = re.compile(r"--[a-z0-9-]{1,60}")
SECTION_NAME = re.compile(r"[a-z0-9-]{1,60}")
SECTION_ID = re.compile(r"e[0-9]{1,4}")
STYLE_VALUE = re.compile(r"[A-Za-z0-9 .,%#()/_-]{0,200}")
FAMILY = re.compile(r"[A-Za-z0-9 _-]{1,40}")
FONT_NAME = re.compile(r"(['\"]?)[A-Za-z0-9 _-]{1,40}\1")  # bare or in matching quotes
SIZE = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,3})?(?:px|rem|em)?")
VAR = re.compile(r"var\((--[a-z0-9-]{1,60})\)")
PAPER_OPEN = re.compile(
    r"<([A-Za-z][A-Za-z0-9]{0,20})\s+id=\"([A-Za-z0-9-]{1,40})\""
    r"(?:\s+style=\{\{(.*)\}\})?\s*(/?)>"
)
PAPER_CLOSE = re.compile(r"</[A-Za-z][A-Za-z0-9]{0,20}>")

SIDES = ("top", "right", "bottom", "left")
PROPERTIES = frozenset(
    {
        "display", "flex-direction", "flex-wrap", "flex-grow", "flex-shrink",
        "flex-basis", "gap", "row-gap", "column-gap", "align-items",
        "align-self", "align-content", "justify-content", "text-align",
        "box-sizing", "width", "max-width", "border-width", "border-style",
        "border-color", "border-radius", "background-color", "color",
        "font-family", "font-size", "font-weight", "line-height",
    }
    | {f"{box}-{side}" for box in ("margin", "padding") for side in SIDES}
)  # fmt: skip
TEXT_PROPERTIES = frozenset(
    {"color", "font-family", "font-size", "font-weight", "line-height", "text-align"}
)
COLOR_PROPERTIES = frozenset({"color", "background-color", "border-color"})
FOLLOWS_MOVE = frozenset({"width", "height", "flex-basis", "flex-grow", "flex-shrink"})
SKIPPED_TAGS = frozenset({"helmet", "script", "style", "noscript", "template", "head"})
VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
     "source", "track", "wbr"}
)  # fmt: skip
# Control, format (bidi and zero-width), private, surrogate, unassigned and
# line or paragraph separator characters: never in text taken from a canvas.
# The zero-width joiner and non-joiner stay: scripts and emoji need them.
UNSAFE_CATEGORIES = frozenset({"Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp"})
JOINERS = frozenset({"\u200c", "\u200d"})
NOT_SHOWN = "(not shown: not accepted)"
SEMANTIC_ROLES = frozenset({"success", "warning", "error", "info"})
ROLE_LABELS = {"text-primary": "Text (primary)", "text-secondary": "Text (secondary)"}
FONT_FIELDS = {"heading": "Heading font", "body": "Body font", "mono": "Monospace font"}


class CheckError(Exception):
    """One line for stderr; the command prints its own skip line."""


@functools.cache
def _token_script() -> Any:
    path = Path(__file__).resolve().parent / "plugin-design-tokens.py"
    spec = importlib.util.spec_from_file_location("plugin_design_tokens_canvas", path)
    if spec is None or spec.loader is None:
        raise CheckError("plugin-design-tokens.py could not be loaded")
    module = importlib.util.module_from_spec(spec)
    # The token script defines dataclasses, which need their module registered.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# --- Frames ----------------------------------------------------------------


@dataclass
class Node:
    key: str
    tag: str
    parent: str | None
    style: list[tuple[str, str]]
    text: list[str] = field(default_factory=list)
    children: list[str] = field(default_factory=list)
    lp: str | None = None
    duplicate: bool = False


def _read_regular(path: str | Path, cap: int, what: str) -> tuple[bytes, float]:
    """At most `cap` bytes of a regular file, and its modification time. The file is
    opened without following a link or blocking on a FIFO, then checked."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise CheckError(f"{what} is not a regular file")
        if info.st_size > cap:
            raise CheckError(f"{what} is over {cap} bytes")
        handle = os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise
    with handle:
        data = handle.read(cap + 1)
    if len(data) > cap:
        raise CheckError(f"{what} is over {cap} bytes")
    return data, info.st_mtime


def _reason(exc: OSError) -> str:
    return (
        "it is a link, not a file"
        if exc.errno == errno.ELOOP
        else (exc.strerror or "unreadable")
    )


def _read(path: str) -> str:
    name = Path(path).name
    try:
        data, _ = _read_regular(path, MAX_BYTES, name)
    except OSError as exc:
        raise CheckError(f"cannot read {name}: {_reason(exc)}") from None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise CheckError(f"{name} is not UTF-8 text") from None


def _add(nodes: dict[str, Node], node: Node) -> None:
    if len(nodes) >= MAX_ELEMENTS:
        raise CheckError(f"more than {MAX_ELEMENTS} elements")
    nodes[node.key] = node
    if node.parent is not None:
        nodes[node.parent].children.append(node.key)


def _kebab(name: str) -> str:
    return re.sub(r"[A-Z]", lambda m: "-" + m.group().lower(), name).lower()


def _style_object(text: str) -> list[tuple[str, str]]:
    """Split the inside of a JSX style={{ ... }}, quote-aware."""
    pairs: list[tuple[str, str]] = []
    i, n = 0, len(text)
    while i < n:
        while i < n and text[i] in " ,":
            i += 1
        if i >= n:
            break
        j = i
        while j < n and (text[j].isalnum() or text[j] in "_$"):
            j += 1
        name = text[i:j]
        while j < n and text[j] == " ":
            j += 1
        if not name or j >= n or text[j] != ":":
            raise CheckError("unreadable style object")
        j += 1
        while j < n and text[j] == " ":
            j += 1
        if j < n and text[j] in "'\"":
            quote, k, buf = text[j], j + 1, []
            while k < n and text[k] != quote:
                if text[k] == "\\" and k + 1 < n:
                    k += 1
                buf.append(text[k])
                k += 1
            if k >= n:
                raise CheckError("unterminated string in a style object")
            value, i = "".join(buf), k + 1
        else:
            k = j
            while k < n and text[k] != ",":
                k += 1
            value, i = text[j:k].strip(), k
        pairs.append((_kebab(name), value))
    return pairs


def parse_paper(text: str) -> dict[str, Node]:
    nodes: dict[str, Node] = {}
    stack: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if line in ("", "(", ")"):
            continue
        match = PAPER_OPEN.fullmatch(line)
        if match:
            tag, key, style, closed = match.groups()
            if key in nodes:
                raise CheckError("a node id appears twice")
            parent = stack[-1] if stack else None
            _add(nodes, Node(key, tag.lower(), parent, _style_object(style or "")))
            if not closed:
                stack.append(key)
        elif PAPER_CLOSE.fullmatch(line):
            if not stack:
                raise CheckError("a closing tag without an element")
            stack.pop()
        elif line.startswith("<"):
            raise CheckError("an element line this version does not read")
        elif stack:
            nodes[stack[-1]].text.append(html.unescape(line))
        else:
            raise CheckError("text outside every element")
    if stack or not nodes:
        raise CheckError("the frame is incomplete")
    return nodes


def _declarations(text: str) -> list[tuple[str, str]]:
    pairs = []
    for part in _split_top(text, ";"):
        name, colon, value = part.partition(":")
        if colon and name.strip():
            pairs.append((name.strip().lower(), value.strip()))
    return pairs


class _ArtboardParser(HTMLParser):
    """Collect the elements of an artboard file, outside helmet and scripts."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.nodes: dict[str, Node] = {}
        self.seen: set[str] = set()
        # tag, own key, skipped, nearest key (own or an ancestor's)
        self.stack: list[tuple[str, str | None, bool, str | None]] = []
        self.open: Counter[str] = Counter()
        self.tags = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags += 1
        if self.tags > MAX_TAGS:
            raise CheckError(f"more than {MAX_TAGS} tags")
        top = self.stack[-1] if self.stack else None
        skipped = bool(top and top[2]) or tag in SKIPPED_TAGS
        nearest = top[3] if top else None
        key: str | None = None
        if not skipped and tag not in ("html", "body", "x-dc"):
            values = dict(attrs)
            key = f"#{len(self.nodes)}"
            style = _declarations(values.get("style") or "")
            node = Node(key, tag, nearest, style)
            lp = values.get("data-lp-id")
            if lp is not None and lp in self.seen:
                node.duplicate = True
            elif lp is not None:
                self.seen.add(lp)
                node.lp = lp
            _add(self.nodes, node)
        if tag not in VOID_TAGS:
            self.stack.append((tag, key, skipped, key or nearest))
            self.open[tag] += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.open[tag]:
            return  # nothing to close: no scan of the stack
        while self.stack:
            closed = self.stack.pop()[0]
            self.open[closed] -= 1
            if closed == tag:
                return

    def handle_data(self, data: str) -> None:
        if self.stack and not self.stack[-1][2] and self.stack[-1][1]:
            self.nodes[self.stack[-1][1]].text.append(data)


def _check_markup(text: str) -> None:
    """Refuse what html.parser rescans to the end of the input over and over
    (quadratic): an unclosed construct at the end, an unclosed comment, and
    <![ or <? sections, which an artboard file never holds."""
    if not text.rstrip().endswith(">"):
        raise CheckError("the artboard file does not end with a tag")
    if "<![" in text or "<?" in text:
        raise CheckError(
            "the artboard file contains <![ or <?, which this version does not read"
        )
    pos = 0
    while (start := text.find("<!--", pos)) >= 0:
        end = text.find("-->", start + 4)
        if end < 0:
            raise CheckError("the artboard file holds an unclosed comment")
        pos = end + 3


def parse_artboard(text: str) -> dict[str, Node]:
    _check_markup(text)
    parser = _ArtboardParser()
    parser.feed(text)
    parser.close()
    if not parser.nodes:
        raise CheckError("the artboard has no elements")
    return parser.nodes


# --- Values ----------------------------------------------------------------


def _split_top(text: str, sep: str) -> list[str]:
    """Split on sep (or on whitespace when sep is " ") outside quotes and ()."""
    parts, buf, quote, depth = [], [], "", 0
    for ch in text:
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and (ch == sep or (sep == " " and ch.isspace())):
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    parts.append("".join(buf))
    return [part.strip() for part in parts if part.strip()]


BORDER_STYLES = frozenset(
    {"none", "hidden", "dotted", "dashed", "solid", "double", "groove", "ridge",
     "inset", "outset"}
)  # fmt: skip


def _longhands(name: str, value: str) -> list[tuple[str, str]]:
    words = _split_top(value, " ")
    for box in ("padding", "margin"):
        if name == box and 1 <= len(words) <= 4:
            top = words[0]
            right = words[1] if len(words) > 1 else top
            bottom = words[2] if len(words) > 2 else top
            left = words[3] if len(words) > 3 else right
            return [
                (f"{box}-{side}", v)
                for side, v in zip(SIDES, (top, right, bottom, left), strict=True)
            ]
        if name in (f"{box}-inline", f"{box}-block") and 1 <= len(words) <= 2:
            first, second = (
                ("left", "right") if name.endswith("inline") else ("top", "bottom")
            )
            return [(f"{box}-{first}", words[0]), (f"{box}-{second}", words[-1])]
        logical = {"inline-start": "left", "inline-end": "right",
                   "block-start": "top", "block-end": "bottom"}  # fmt: skip
        for suffix, side in logical.items():
            if name == f"{box}-{suffix}":
                return [(f"{box}-{side}", value)]
    if name == "border" and words:
        out = []
        for word in words:
            if word.lower() in BORDER_STYLES:
                out.append(("border-style", word))
            elif re.fullmatch(r"[0-9.]+[a-z%]*|thin|medium|thick", word):
                out.append(("border-width", word))
            else:
                out.append(("border-color", word))
        return out
    if name == "flex" and len(words) == 1 and re.fullmatch(r"[0-9.]+", words[0]):
        return [("flex-grow", words[0]), ("flex-shrink", "1"), ("flex-basis", "0%")]
    if name == "flex" and len(words) == 3:
        return list(zip(("flex-grow", "flex-shrink", "flex-basis"), words, strict=True))
    return [(name, value)]


def _expand(
    pairs: list[tuple[str, str]], tokens: dict[str, str]
) -> dict[str, tuple[str, str]]:
    """Longhand property -> (value as written, value with var() resolved)."""
    out: dict[str, tuple[str, str]] = {}
    for name, value in pairs:
        for prop, raw in _longhands(name, value):
            match = VAR.fullmatch(raw.strip())
            resolved = tokens.get(match.group(1), raw) if match else raw
            out[prop] = (raw.strip(), resolved)
    return out


def _face_free(stack: str) -> str:
    """Drop a leading face name such as "Lora-Regular_Bold" before "Lora"."""
    entries = _split_top(stack, ",")
    names = [entry.strip("'\" ") for entry in entries]
    if len(entries) > 1 and names[0].startswith(names[1] + "-"):
        entries = entries[1:]
    return ", ".join(entries)


def _normal(prop: str, value: str | None) -> str | None:
    if value is None:
        return None
    text = " ".join(value.split())
    if prop in COLOR_PROPERTIES:
        return _token_script().parse_color(text) or text.lower()
    if prop == "font-family":
        return _face_free(text)
    if text == "0" and prop.startswith(("padding", "margin", "gap", "border")):
        return "0px"
    return text


def _typed(kind: str, value: str | None) -> str | None:
    """A specimen value checked by field type, or None."""
    if value is None:
        return None
    text = " ".join(value.split())
    if kind == "color":
        return _token_script().parse_color(text)
    if kind == "font":
        entries = _split_top(_face_free(text), ",")
        family = entries[0].strip("'\" ") if entries else ""
        return family if FAMILY.fullmatch(family) else None
    lowered = text.lower()
    if not SIZE.fullmatch(lowered):
        return None
    return lowered if lowered[-1].isalpha() else lowered + "px"


def _valid_style(prop: str, value: str | None) -> bool:
    if value is None:
        return True
    if prop == "font-family":  # family names only
        return len(value) <= 200 and all(
            FONT_NAME.fullmatch(name.strip()) for name in value.split(",")
        )
    return "url(" not in value.lower() and bool(STYLE_VALUE.fullmatch(value))


def _joined(text: str, i: int) -> bool:
    """A joiner sits between two visible characters, never in a run."""
    if not 0 < i < len(text) - 1:
        return False
    before, after = text[i - 1], text[i + 1]
    return not (before.isspace() or after.isspace() or {before, after} & JOINERS)


def _valid_text(text: str) -> bool:
    if len(text) > 500:
        return False
    for i, ch in enumerate(text):
        if ch in JOINERS:
            if not _joined(text, i):
                return False
        elif ch != "\n" and unicodedata.category(ch) in UNSAFE_CATEGORIES:
            return False
    return True


# --- Tracked elements ------------------------------------------------------


@dataclass
class View:
    lp: str
    key: str
    tag: str
    parent: str | None
    style: dict[str, tuple[str, str]]
    text: str


@dataclass
class Frame:
    nodes: dict[str, Node]
    lp_of: dict[str, str]
    text_children: set[str]
    bad: set[str]
    tokens: dict[str, str]
    views: dict[str, View] = field(default_factory=dict)
    children: dict[str | None, list[str]] = field(default_factory=dict)
    index: dict[str, int] = field(default_factory=dict)

    def tracked_parent(self, key: str) -> str | None:
        parent = self.nodes[key].parent
        while parent is not None and parent not in self.lp_of:
            parent = self.nodes[parent].parent
        return self.lp_of.get(parent) if parent is not None else None

    def build(self) -> None:
        self.index = {key: n for n, key in enumerate(self.nodes)}
        for key, node in self.nodes.items():
            lp = self.lp_of.get(key)
            if lp is None:
                continue
            style = _expand(node.style, self.tokens)
            texts = list(node.text)
            for child in node.children:
                if child in self.text_children:
                    for prop, pair in _expand(
                        self.nodes[child].style, self.tokens
                    ).items():
                        if prop in TEXT_PROPERTIES:
                            style[prop] = pair
                    texts.extend(self.nodes[child].text)
            parent = self.tracked_parent(key)
            text = " ".join(" ".join(texts).split())
            self.views[lp] = View(lp, key, node.tag, parent, style, text)
            self.children.setdefault(parent, []).append(lp)

    def after(self, parent: str | None, key: str) -> str | None:
        """The tracked sibling written before `key` under `parent`, if any."""
        siblings = self.children.get(parent, [])
        n = bisect.bisect_left(
            siblings, self.index[key], key=lambda lp: self.index[self.views[lp].key]
        )
        return siblings[n - 1] if n else None

    def subtree_text(self, key: str) -> str:
        pending = [key]
        while pending:
            node = self.nodes[pending.pop()]
            text = " ".join(" ".join(node.text).split())
            if text:
                return text if _valid_text(text) else ""
            pending.extend(reversed(node.children))
        return ""


def _value(view: View, prop: str) -> tuple[str | None, str | None]:
    pair = view.style.get(prop)
    if pair is None:
        default = "0px" if prop.startswith(("padding-", "margin-")) else None
        return None, default
    return pair[0], _normal(prop, pair[1])


def _binding(base_raw: str | None, cur_raw: str | None) -> dict[str, str]:
    was = VAR.fullmatch(base_raw or "")
    now = VAR.fullmatch(cur_raw or "")
    if now and (not was or was.group(1) != now.group(1)):
        return {"token": now.group(1), "binding": "attached"}
    if was and not now:
        return {"token": was.group(1), "binding": "detached"}
    return {}


def _out_of_order(base: list[str], cur: list[str]) -> list[str]:
    """Elements outside the longest run kept in baseline order."""
    position = {lp: n for n, lp in enumerate(base)}
    seq = [position[lp] for lp in cur]
    tails: list[int] = []
    tail_at: list[int] = []
    previous = [-1] * len(seq)
    for i, value in enumerate(seq):
        k = bisect.bisect_left(tails, value)
        if k == len(tails):
            tails.append(value)
            tail_at.append(i)
        else:
            tails[k] = value
            tail_at[k] = i
        previous[i] = tail_at[k - 1] if k else -1
    keep: set[int] = set()
    i = tail_at[-1] if tail_at else -1
    while i >= 0:
        keep.add(i)
        i = previous[i]
    return [lp for n, lp in enumerate(cur) if n not in keep]


class Report:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.ignored: list[dict[str, str]] = []
        self.seen: set[tuple[str, str, str]] = set()

    def ignore(self, lp: str, prop: str, reason: str) -> None:
        entry = {"id": lp, "reason": reason}
        if prop:
            entry["property"] = prop if re.fullmatch(r"-?[a-z-]{1,40}", prop) else "?"
        key = (lp, entry.get("property", ""), reason)
        if key not in self.seen:
            self.seen.add(key)
            if len(self.ignored) < MAX_IGNORED:
                self.ignored.append(entry)

    def result(self) -> dict[str, Any]:
        ignored = list(self.ignored)
        if len(self.seen) > len(self.ignored):
            more = len(self.seen) - len(self.ignored)
            ignored.append({"id": "more", "reason": f"{more} more not listed"})
        return {"items": self.items, "ignored": ignored}


def _changed_props(base: View, cur: View) -> list[tuple[str, str | None, str | None]]:
    changes = []
    for prop in sorted(set(base.style) | set(cur.style)):
        _, was = _value(base, prop)
        _, now = _value(cur, prop)
        if was != now:
            changes.append((prop, was, now))
    return changes


def _tops(
    frame: Frame, keys: set[str], section: bool, inside: bool = True
) -> list[str]:
    """Topmost nodes of `keys`; in a section, only those inside an element LaunchPad
    wrote, or with `inside` false only those outside every such element."""
    return [
        k
        for k in frame.nodes
        if k in keys
        and frame.nodes[k].parent not in keys
        and (not section or (frame.tracked_parent(k) is not None) == inside)
    ]


def _untracked(frame: Frame, section: bool) -> set[str]:
    return {
        k
        for k, node in frame.nodes.items()
        if k not in frame.lp_of and k not in frame.bad and (section or node.duplicate)
    }


def _added_candidates(
    base: Frame, cur: Frame, paper: bool, section: bool, inside: bool = True
) -> list[str]:
    if paper:
        new = {k for k in cur.nodes if k not in base.nodes and k not in cur.bad}
        return _tops(cur, new, section, inside)
    # Claude Design nodes have no id of their own: an untracked subtree the baseline
    # already holds (an addition read back earlier) is not new.
    known = Counter(
        _subtree_sig(base, k)
        for k in _tops(base, _untracked(base, section), section, inside)
    )
    out = []
    for k in _tops(cur, _untracked(cur, section), section, inside):
        sig = _subtree_sig(cur, k)
        if known[sig] > 0:
            known[sig] -= 1
        else:
            out.append(k)
    return out


def _first_tracked(frame: Frame, key: str) -> str | None:
    """The first tracked element inside `key`, in document order, if any."""
    pending = list(reversed(frame.nodes[key].children))
    while pending:
        k = pending.pop()
        if k in frame.lp_of:
            return frame.lp_of[k]
        pending.extend(reversed(frame.nodes[k].children))
    return None


def _subtree_sig(frame: Frame, key: str) -> tuple[Any, ...]:
    """An untracked subtree by its tracked parent and its untracked nodes' depth,
    tags, styles and text; tracked elements inside it are left out, so edits to
    them do not make a wrapper read as new."""
    parts: list[tuple[Any, ...]] = []
    pending = [(key, 0)]
    while pending:
        k, depth = pending.pop()
        node = frame.nodes[k]
        parts.append((depth, node.tag, tuple(node.style), tuple(node.text)))
        pending.extend(
            (child, depth + 1)
            for child in reversed(node.children)
            if child not in frame.lp_of
        )
    return (frame.tracked_parent(key), tuple(parts))


def diff_section(base: Frame, cur: Frame, paper: bool, report: Report) -> None:
    moved: set[str] = set()

    def move(lp: str, was: str | None, now: str | None) -> None:
        moved.add(lp)
        after = cur.after(now, cur.views[lp].key)
        report.items.append(
            {"kind": "moved", "id": lp, "was": was, "now": now, "after": after}
        )

    for lp, b in base.views.items():
        c = cur.views.get(lp)
        if c is not None and b.parent != c.parent:
            move(lp, b.parent, c.parent)
    for parent, order in base.children.items():
        common_base = [
            lp for lp in order if lp in cur.views and cur.views[lp].parent == parent
        ]
        kept = set(common_base)
        common_cur = [lp for lp in cur.children.get(parent, []) if lp in kept]
        for lp in _out_of_order(common_base, common_cur):
            move(lp, parent, parent)
    for lp, b in base.views.items():
        c = cur.views.get(lp)
        if c is None:
            if b.parent not in base.views or b.parent in cur.views:
                report.items.append({"kind": "removed", "id": lp})
            continue
        if b.tag != c.tag:
            report.ignore(lp, "", "its element type changed on the canvas")
        for prop, was, now in _changed_props(b, c):
            if lp in moved and prop in FOLLOWS_MOVE:
                report.ignore(lp, prop, "follows the move")
            elif prop not in PROPERTIES:
                report.ignore(lp, prop, "not read back from the canvas")
            elif not _valid_style(prop, now):
                report.ignore(lp, prop, "value not accepted")
            else:
                item = {
                    "kind": "style",
                    "id": lp,
                    "property": prop,
                    "was": was if _valid_style(prop, was) else NOT_SHOWN,
                    "now": now,
                }
                item.update(_binding(_value(b, prop)[0], _value(c, prop)[0]))
                report.items.append(item)
        if b.text != c.text:
            if _valid_text(c.text):
                was_text = b.text if _valid_text(b.text) else NOT_SHOWN
                report.items.append(
                    {"kind": "text", "id": lp, "was": was_text, "now": c.text}
                )
            else:
                report.ignore(lp, "", "text not accepted")
    for _ in _added_candidates(base, cur, paper, section=True, inside=False):
        report.ignore("outside", "", "an element added outside the section")
    for lp in cur.views:
        if lp not in base.views:
            report.ignore(lp, "", "an element with an id the frame did not have")
    added = []
    for key in _added_candidates(base, cur, paper, section=True):
        wrapped = _first_tracked(cur, key)
        parent = cur.tracked_parent(key)
        if wrapped is not None:
            # A new wrapper around existing elements is a structure edit the code
            # cannot take as one added element.
            report.ignore(wrapped, "", "a new element around existing elements")
        elif parent is not None and parent not in base.views:
            # Its parent is itself unknown to the code (an id the frame did not have).
            report.ignore(parent, "", "an element with an id the frame did not have")
        else:
            added.append(key)
    for n, key in enumerate(added, start=1):
        parent = cur.tracked_parent(key)
        after = cur.after(parent, key)
        while after is not None and after not in base.views:
            after = cur.after(parent, cur.views[after].key)
        tag = cur.nodes[key].tag
        report.items.append(
            {
                "kind": "added",
                "id": f"added-{n}",
                "parent": parent,
                "after": after,
                "tag": tag if re.fullmatch(r"[a-z][a-z0-9]{0,20}", tag) else "div",
                "text": cur.subtree_text(key),
            }
        )


def _field(lp: str) -> tuple[str, str, str] | None:
    """(value type, canvas property, DESIGN_SYSTEM.md field) of a specimen id."""
    role = lp.removeprefix("color-")
    if lp.startswith("color-") and role in _token_script().ROLE_KEYS:
        table = "Semantic Colors" if role in SEMANTIC_ROLES else "Core Colors"
        label = ROLE_LABELS.get(role, role.capitalize())
        return "color", "background-color", f"{table}: {label}, Value"
    font = lp.removeprefix("font-")
    if lp.startswith("font-") and font in FONT_FIELDS:
        return "font", "font-family", f"Typography: {FONT_FIELDS[font]}"
    if lp == "size-base":
        return "size", "font-size", "Typography: Base size"
    space = re.fullmatch(r"space-([0-9]{1,4})", lp)
    if space:
        return "space", "width", f"Spacing & Layout: Scale entry {space.group(1)}"
    if lp == "radius":
        return "size", "border-radius", "Spacing & Layout: Radius"
    return None


def _scale_entry(label: str, was: str | None) -> str:
    """A spacing field names the entry the swatch held before, not its id's number:
    after an applied change the id keeps its first value."""
    match = re.fullmatch(r"([0-9]{1,4})px", was or "")
    if label.startswith("Spacing & Layout: Scale entry ") and match:
        return f"Spacing & Layout: Scale entry {match.group(1)}"
    return label


def _token_id(name: str) -> str | None:
    for pattern, template in (
        (r"--color-lp-([a-z-]{1,30})", "color-{}"),
        (r"--font-lp-(heading|body|mono)", "font-{}"),
        (r"--text-lp-(base)", "size-{}"),
        (r"--spacing-lp-([0-9]{1,4})", "space-{}"),
        (r"--radius-(lp)", "radius"),
    ):
        match = re.fullmatch(pattern, name)
        if match:
            lp = template.format(match.group(1))
            return lp if _field(lp) else None
    return None


def _samples(frame: Frame) -> list[tuple[Any, ...]]:
    """Claude Design specimen samples (nodes without an id) in document order;
    an added copy of a tracked element is reported on its own."""
    return [
        (node.tag, tuple(node.style), " ".join(" ".join(node.text).split()))
        for key, node in frame.nodes.items()
        if key not in frame.lp_of and key not in frame.bad and not node.duplicate
    ]


def diff_specimen(base: Frame, cur: Frame, paper: bool, report: Report) -> None:
    done: set[str] = set()
    for parent, order in base.children.items():
        kept = {
            lp for lp in order if lp in cur.views and cur.views[lp].parent == parent
        }
        common_base = [lp for lp in order if lp in kept]
        common_cur = [lp for lp in cur.children.get(parent, []) if lp in kept]
        for lp in _out_of_order(common_base, common_cur):
            report.ignore(lp, "", "moved on the canvas")
    for lp in [*base.views, *(lp for lp in cur.views if lp not in base.views)]:
        b, c, spec = base.views.get(lp), cur.views.get(lp), _field(lp)
        if b is None or c is None:
            report.ignore(
                lp, "", "an added element" if b is None else "removed from the canvas"
            )
            continue
        if b.parent != c.parent:
            report.ignore(lp, "", "moved on the canvas")
        if b.text != c.text:
            report.ignore(lp, "", "a typed label")
        if b.tag != c.tag:
            report.ignore(lp, "", "its element type changed on the canvas")
        for prop, _, _ in _changed_props(b, c):
            if spec is None or prop != spec[1]:
                report.ignore(lp, prop, "not a design-system field")
        if spec is None:
            continue
        kind, prop, label = spec
        base_raw, base_value = b.style.get(prop, (None, None))
        cur_raw, cur_value = c.style.get(prop, (None, None))
        was, now = _typed(kind, base_value), _typed(kind, cur_value)
        if (was or _normal(prop, base_value)) == (now or _normal(prop, cur_value)):
            continue
        done.add(lp)
        if now is None:
            report.ignore(lp, prop, f"not a {kind} value")
            continue
        item: dict[str, Any] = {
            "kind": "style",
            "id": lp,
            "property": prop,
            "was": was,
            "now": now,
        }
        same_token = VAR.fullmatch(base_raw or "")
        if (
            same_token
            and VAR.fullmatch(cur_raw or "")
            and same_token.group(0) == cur_raw
        ):
            item["kind"], item["property"] = "token", same_token.group(1)
        else:
            item.update(_binding(base_raw, cur_raw))
        item["field"] = _scale_entry(label, was)
        report.items.append(item)
    for name in [*base.tokens, *(n for n in cur.tokens if n not in base.tokens)]:
        before, after = base.tokens.get(name), cur.tokens.get(name)
        lp = _token_id(name)
        if before == after or (lp is not None and lp in done):
            continue
        if lp is None:
            report.ignore("token", name, "not a design-system token")
            continue
        spec = _field(lp)
        if spec is None:
            continue
        view = cur.views.get(lp)
        if view is None:
            # Only fields drawn with an id are editable: a source-owned field is
            # drawn without one, so its token is not read back either.
            report.ignore(lp, name, "no layer for this token on the specimen")
            continue
        raw = view.style.get(spec[1], ("", ""))[0]
        if raw == f"var({name})":
            continue
        if raw:
            # The layer no longer uses the token, so the layer's own value wins.
            report.ignore(lp, name, "the layer no longer uses this token")
            continue
        now = _typed(spec[0], after)
        if now is None:
            report.ignore(lp, name, f"not a {spec[0]} value")
        else:
            was = _typed(spec[0], before)
            report.items.append(
                {
                    "kind": "token",
                    "id": lp,
                    "property": name,
                    "was": was,
                    "now": now,
                    "field": _scale_entry(spec[2], was),
                }
            )
    spacing = {
        lp: _typed("space", view.style.get("width", ("", None))[1])
        for lp, view in cur.views.items()
        if lp.startswith("space-")
    }
    counts = Counter(spacing.values())
    kept_items = []
    for item in report.items:
        lp = item["id"]
        own = 1 if spacing.get(lp) == item["now"] else 0
        if lp.startswith("space-") and counts[item["now"]] - own > 0:
            report.ignore(lp, item["property"], "equals another scale entry")
        else:
            kept_items.append(item)
    report.items = kept_items
    if paper:
        for key, node in base.nodes.items():
            if key in base.lp_of or key in base.text_children or key in base.bad:
                continue
            now_node = cur.nodes.get(key)
            if now_node is None or (now_node.style, now_node.text) != (
                node.style,
                node.text,
            ):
                report.ignore("sample", "", "an edit to a sample")
    elif _samples(base) != _samples(cur):
        report.ignore("sample", "", "an edit to a sample")
    for _ in _added_candidates(base, cur, paper, section=False):
        report.ignore("added", "", "an added element")


# --- Loading ---------------------------------------------------------------


def _json(path: str) -> Any:
    try:
        return json.loads(_read(path))
    except (json.JSONDecodeError, RecursionError):
        raise CheckError(f"{Path(path).name} is not JSON") from None


def _token_list(path: str | None, report: Report) -> dict[str, str]:
    if path is None:
        return {}
    data = _json(path)
    entries = data.get("tokens") if isinstance(data, dict) else data
    if not isinstance(entries, list) or len(entries) > MAX_ELEMENTS:
        raise CheckError("unreadable token list")
    tokens: dict[str, str] = {}
    for entry in entries:
        name = entry.get("name") if isinstance(entry, dict) else None
        value = entry.get("value") if isinstance(entry, dict) else None
        if not isinstance(name, str) or not isinstance(value, (str, int, float)):
            raise CheckError("unreadable token list")
        if TOKEN_NAME.fullmatch(name):
            tokens[name] = str(value)
        else:
            report.ignore("token", "", "unreadable token name")
    return tokens


def _frame(
    nodes: dict[str, Node],
    ids: dict[str, str],
    text_children: set[str],
    tokens: dict[str, str],
    report: Report,
) -> Frame:
    lp_of, bad = {}, set()
    for key, value in ids.items():
        if key not in nodes:
            continue
        lp = value.removeprefix("lp-")
        if LP_ID.fullmatch(lp):
            lp_of[key] = lp
        else:
            bad.add(key)
            report.ignore("?", "", "unreadable id")
    frame = Frame(nodes, lp_of, text_children & set(nodes), bad, tokens)
    frame.build()
    return frame


def run_diff(args: argparse.Namespace) -> dict[str, Any]:
    paper = args.canvas == "paper"
    if paper and args.map is None:
        raise CheckError("--map is required for paper")
    if not paper and (args.map is not None or args.tokens is not None):
        raise CheckError("--map and --tokens are only for paper")
    map_path: str | None = args.map
    report = Report()
    before_tokens, after_tokens = args.tokens or (None, None)
    tokens_b = _token_list(before_tokens, report)
    tokens_a = _token_list(after_tokens, report)
    if map_path is not None:
        mapping = _json(map_path)
        if not isinstance(mapping, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in mapping.items()
        ):
            raise CheckError("unreadable node map")
        nodes_b = parse_paper(_read(args.baseline))
        nodes_a = parse_paper(_read(args.current))
        ids_b = ids_a = mapping
        mapped = {k for k in mapping if k in nodes_b}
        texts = {
            k
            for k, node in nodes_b.items()
            if k not in mapping and node.parent in mapped
        }
    else:
        nodes_b = parse_artboard(_read(args.baseline))
        nodes_a = parse_artboard(_read(args.current))
        ids_b = {k: n.lp for k, n in nodes_b.items() if n.lp is not None}
        ids_a = {k: n.lp for k, n in nodes_a.items() if n.lp is not None}
        texts = set()
    base = _frame(nodes_b, ids_b, texts, tokens_b, report)
    cur = _frame(nodes_a, ids_a, texts, tokens_a, report)
    lps = set(base.views)
    if not lps:
        raise CheckError("the baseline holds no LaunchPad ids")
    sections = {lp for lp in lps if SECTION_ID.fullmatch(lp)}
    if sections == lps:
        diff_section(base, cur, paper, report)
    elif not sections:
        diff_specimen(base, cur, paper, report)
    else:
        raise CheckError("the baseline mixes section and specimen ids")
    return report.result()


# --- png ---------------------------------------------------------------------


def run_png(section: str, out: str) -> dict[str, str]:
    if not SECTION_NAME.fullmatch(section):
        raise CheckError("the section name must be lowercase letters, digits and -")
    source = Path.home() / "Downloads" / f"{section} _ desktop.png"
    folder = Path(out)
    if not folder.is_dir():
        raise CheckError("--out is not a folder")
    try:
        data, mtime = _read_regular(source, MAX_PNG, "the picture in Downloads")
    except FileNotFoundError:
        raise CheckError("the picture was not found in Downloads") from None
    except OSError as exc:
        raise CheckError(f"the picture in Downloads: {_reason(exc)}") from None
    if not -5 <= time.time() - mtime <= PNG_AGE_SECONDS:
        raise CheckError("the picture in Downloads is not from the last two minutes")
    if not data.startswith(PNG_SIGNATURE):
        raise CheckError("the file in Downloads is not a PNG")
    target = folder / f"{section}-canvas.png"
    partial = folder / f".{section}-canvas.png.partial"
    try:
        partial.unlink(missing_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL  # O_EXCL refuses a link
        with os.fdopen(os.open(partial, flags, 0o644), "wb") as handle:
            handle.write(data)
        os.replace(partial, target)
    except OSError as exc:
        raise CheckError(f"the picture could not be saved: {exc.strerror}") from None
    try:
        source.unlink()
    except OSError:
        raise CheckError("the picture was saved but is still in Downloads") from None
    return {"png": str(target)}


# --- CLI ---------------------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise CheckError(message)


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="plugin-canvas-check.py", description="Design canvas read-back check"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    diff = sub.add_parser("diff", help="compare a canvas frame with its baseline")
    diff.add_argument("--canvas", required=True, choices=("paper", "claude-design"))
    diff.add_argument("baseline")
    diff.add_argument("current")
    diff.add_argument("--map")
    diff.add_argument("--tokens", nargs=2, metavar=("BEFORE", "AFTER"))
    png = sub.add_parser("png", help="move Paper's exported PNG out of Downloads")
    png.add_argument("--section", required=True)
    png.add_argument("--out", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
        if args.command == "diff":
            result: dict[str, Any] = run_diff(args)
        else:
            result = run_png(args.section, args.out)
    except CheckError as exc:
        print(f"plugin-canvas-check: {' '.join(str(exc).split())}", file=sys.stderr)
        return 1
    except Exception as exc:  # one line, never a traceback, whatever fails
        print(f"plugin-canvas-check: unexpected {type(exc).__name__}", file=sys.stderr)
        return 1
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
