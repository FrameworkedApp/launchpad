#!/usr/bin/env python3
"""Read design token files and compute contrast for DESIGN_SYSTEM.md.

Usage:
  plugin-design-tokens.py read [--repo-root <dir>] <file>
  plugin-design-tokens.py contrast [--repo-root <dir>] <DESIGN_SYSTEM.md>

read      Prints, as JSON, the roles and tokens of one token file: the Design
          Tokens Community Group format (*.tokens.json) or a CSS file of
          custom properties (a Tailwind v4 @theme file is one).
contrast  Prints a finished "### Contrast" Markdown section computed, with
          the WCAG 2.x contrast ratio, from the Core Colors and Semantic
          Colors tables of a DESIGN_SYSTEM.md.

The file is opened once and nothing else is opened, run or fetched. Every
failure exits 2 with one fixed line on stderr and never echoes input text.
--repo-root defaults to $LP_REPO_ROOT, then the working directory.

The rules implemented here are the design system contract:
skills/lp-frontend-design/references/design-system-contract.md.
"""

from __future__ import annotations

import colorsys
import json
import math
import os
import posixpath
import re
import stat
import sys
from dataclasses import dataclass, field, replace
from typing import Literal

Specificity = tuple[int, int, int]
# The modes a CSS declaration applies in: light only (its selector excludes
# the dark marker), both, or dark only.
Mode = Literal["light", "both", "dark"]
# (important, layer order, specificity, source order): the larger one wins.
Key = tuple[int, tuple[int, ...], Specificity, int]

CONTRACT_VERSION = 1

ROLE_KEYS = (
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

CONTRAST_PAIRS = (
    ("text-primary", "background", 4.5),
    ("text-primary", "surface", 4.5),
    ("text-secondary", "background", 4.5),
    ("text-secondary", "surface", 4.5),
    ("primary", "background", 3.0),
    ("success", "background", 3.0),
    ("warning", "background", 3.0),
    ("error", "background", 3.0),
    ("info", "background", 3.0),
)

PATH_LINE = (
    "plugin-design-tokens: path refused (a regular file inside the repository, "
    "named with letters, digits and _ @ . / - only)"
)
SIZE_LINE = "plugin-design-tokens: file too large (over 1,000,000 bytes)"
ENCODING_LINE = "plugin-design-tokens: file is not UTF-8"
PARSE_LINE = "plugin-design-tokens: file could not be parsed"
FORMAT_LINE = "plugin-design-tokens: no content in a supported format"
NOTE_LINE = (
    "The 3:1 rows cover large text and non-text use only. "
    "Text placed on a role's fill is not checked."
)

MAX_BYTES = 1_000_000
MAX_TOKENS = 500
MAX_SKIPPED_NAMES = 20
MAX_REFERENCE_DEPTH = 16
MAX_NESTING = 32
# JSON bracket depth, checked before parsing so no Python version's recursion
# limit decides the outcome; deeper than any token path the reader accepts.
MAX_JSON_DEPTH = 64
MAX_VALUE_CHARS = 1000
MAX_PRELUDE_CHARS = 2000
MAX_CELL_CHARS = 200
MAX_TABLE_COLUMNS = 12

PATH_PATTERN = re.compile(r"[A-Za-z0-9_@./-]{1,200}")
NAME_PATTERN = re.compile(r"(?:--)?[A-Za-z0-9_.-]{1,80}")
# Each digit run can be matched one way only, so a failed match is linear.
_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
NUMBER_PATTERN = re.compile(_NUMBER)
DIMENSION_PATTERN = re.compile(f"({_NUMBER})([A-Za-z%]{{1,8}})?")
HEX_PATTERN = re.compile(r"#(?:[0-9a-f]{3}|[0-9a-f]{6})")
FAMILY_PATTERN = re.compile(r"[A-Za-z0-9 -]{1,40}")
FUNCTION_PATTERN = re.compile(r"(rgba?|hsla?|oklch)\(([^()]*)\)")
DTCG_ALIAS = re.compile(r"\{([A-Za-z0-9_.-]{1,80})\}")
CSS_VAR = re.compile(r"var\(\s*(--[A-Za-z0-9_.-]{1,80})\s*\)")
CELL_COLOR = re.compile(
    r"#[0-9A-Fa-f]{3,8}(?![0-9A-Za-z])|(?:rgba?|hsla?|oklch)\([^()]{0,120}\)",
    re.IGNORECASE,
)
# One simple selector, matched against lowercased text; the two runs around a
# quoted attribute value cannot overlap, so a failed match is linear.
SIMPLE_SELECTOR = re.compile(
    r"(?P<type>\*|[a-z][a-z0-9-]*)"
    r"|\.(?P<cls>-?[a-z_][a-z0-9_-]*)"
    r"|#(?P<id>-?[a-z_][a-z0-9_-]*)"
    r"|(?P<attr>\[[^\]\"']*(?:(?:\"[^\"]*\"|'[^']*')[^\]\"']*)?\])"
    r"|:(?P<pseudo>[a-z-]+)(?:\((?P<inner>[^()]*)\))?"
)
AT_RULE = re.compile(r"@([A-Za-z-]+)(.*)", re.DOTALL)
LAYER_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*(?:\.[A-Za-z_][A-Za-z0-9_-]*)*")
IMPORTANT = re.compile(r"!\s*important\s*$", re.IGNORECASE)
DARK_QUERY = "(prefers-color-scheme:dark)"
# Ranks declarations made directly in a layer after the layers nested in it.
LAST = 1 << 30
DARK_ATTRIBUTE = re.compile(r"\[\s*data-theme\s*=\s*(?:\"dark\"|'dark'|dark)\s*\]")
NOT_FONT_WORDS = ("size", "weight", "leading", "tracking", "spacing", "height", "style")


class Failure(Exception):
    """A refusal that ends the run with exit 2 and one fixed stderr line."""

    def __init__(self, line: str) -> None:
        super().__init__(line)
        self.line = line


# --- files --------------------------------------------------------------------


def parse_args(argv: list[str]) -> tuple[str, str, str]:
    if not argv or argv[0] not in ("read", "contrast"):
        raise Failure(PATH_LINE)
    root = os.environ.get("LP_REPO_ROOT") or os.getcwd()
    positional: list[str] = []
    rest = argv[1:]
    index = 0
    while index < len(rest):
        if rest[index] == "--repo-root":
            if index + 1 >= len(rest):
                raise Failure(PATH_LINE)
            root = rest[index + 1]
            index += 2
            continue
        positional.append(rest[index])
        index += 1
    if len(positional) != 1:
        raise Failure(PATH_LINE)
    return argv[0], root, positional[0]


def resolve_path(root_arg: str, given: str) -> tuple[str, str]:
    """Apply the path rule; return the real path and the checked relative path."""
    root = os.path.realpath(root_arg)
    if not os.path.isdir(root):
        raise Failure(PATH_LINE)
    rel = given
    if os.path.isabs(given):
        parent = os.path.realpath(os.path.dirname(given))
        rel = os.path.relpath(os.path.join(parent, os.path.basename(given)), root)
    if not PATH_PATTERN.fullmatch(rel) or rel.startswith("-") or ".." in rel.split("/"):
        raise Failure(PATH_LINE)
    rel = posixpath.normpath(rel)
    full = os.path.realpath(os.path.join(root, rel))
    if full == root or os.path.commonpath([root, full]) != root:
        raise Failure(PATH_LINE)
    return full, rel


def _open_inside(root: str, full: str, flags: int) -> int:
    """Open full by walking down from root, refusing a symlink at every step.

    The containment check in resolve_path cannot see a directory swapped for a
    symlink after it ran; opening each component relative to its parent's
    descriptor, without following links, keeps the open inside root.
    """
    no_follow = getattr(os, "O_NOFOLLOW", 0)
    directory_flag = getattr(os, "O_DIRECTORY", 0)
    if os.open not in os.supports_dir_fd or not (no_follow and directory_flag):
        return os.open(full, flags)
    parts = os.path.relpath(full, root).split(os.sep)
    directory = os.open(root, os.O_RDONLY | directory_flag)
    try:
        for part in parts[:-1]:
            child = os.open(
                part, os.O_RDONLY | directory_flag | no_follow, dir_fd=directory
            )
            os.close(directory)
            directory = child
        return os.open(parts[-1], flags, dir_fd=directory)
    finally:
        os.close(directory)


def read_bytes(root: str, full: str) -> bytes:
    flags = os.O_RDONLY
    for name in ("O_NONBLOCK", "O_NOFOLLOW", "O_BINARY"):
        flags |= getattr(os, name, 0)
    try:
        fd = _open_inside(root, full, flags)
    except OSError as exc:
        raise Failure(PATH_LINE) from exc
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise Failure(PATH_LINE)
    with os.fdopen(fd, "rb") as handle:
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise Failure(SIZE_LINE)
    return data


def decode(data: bytes) -> str:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Failure(ENCODING_LINE) from exc
    return text.removeprefix("\ufeff")


# --- values -------------------------------------------------------------------


def _finite(text: str) -> float | None:
    if len(text) > MAX_VALUE_CHARS or not NUMBER_PATTERN.fullmatch(text):
        return None
    number = float(text)
    return number if math.isfinite(number) else None


def _as_float(value: object) -> float | None:
    """A JSON number as a finite float; bools and infinities are None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _format_number(number: float) -> str:
    if number.is_integer() and abs(number) < 1e15:
        return str(int(number))
    return f"{number:.6g}"


def _unit(number: float) -> float:
    return min(max(number, 0.0), 1.0)


def _to_hex(channels: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{int(_unit(c) * 255 + 0.5):02x}" for c in channels)


def _component(token: str, percent_scale: float) -> float | None:
    if token.endswith("%"):
        number = _finite(token[:-1])
        return None if number is None else number / 100 * percent_scale
    return _finite(token)


def _hue(token: str) -> float | None:
    return _finite(token.removesuffix("deg"))


def _split_function_args(inner: str) -> tuple[list[str], str | None] | None:
    if "," in inner:
        parts = [part.strip() for part in inner.split(",")]
        if len(parts) == 4:
            return parts[:3], parts[3]
        return (parts, None) if len(parts) == 3 else None
    main, slash, alpha = inner.partition("/")
    parts = main.split()
    if len(parts) != 3 or (slash and len(alpha.split()) != 1):
        return None
    return parts, (alpha.strip() if slash else None)


def _srgb_encode(linear: float) -> float:
    linear = _unit(linear)
    if linear <= 0.0031308:
        return 12.92 * linear
    return 1.055 * linear ** (1 / 2.4) - 0.055


def oklch_to_hex(lightness: float, chroma: float, hue: float) -> str | None:
    """OKLCH to sRGB hex; each linear channel is clamped to 0 to 1 before encoding.

    Returns None when a value is too large to convert.
    """
    radians = math.radians(hue)
    a = chroma * math.cos(radians)
    b = chroma * math.sin(radians)
    try:
        l_ = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
        m_ = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
        s_ = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    except OverflowError:
        return None
    red = 4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_
    green = -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_
    blue = -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_
    if not all(math.isfinite(channel) for channel in (red, green, blue)):
        return None
    return _to_hex((_srgb_encode(red), _srgb_encode(green), _srgb_encode(blue)))


def parse_color(text: str) -> str | None:
    """Return six-digit lowercase hex for #rgb, #rrggbb, rgb(), hsl() or oklch()."""
    value = text.strip().lower()
    if len(value) > MAX_CELL_CHARS:
        return None
    if value.startswith("#"):
        if not HEX_PATTERN.fullmatch(value):
            return None
        digits = value[1:]
        return "#" + (digits if len(digits) == 6 else "".join(c * 2 for c in digits))
    match = FUNCTION_PATTERN.fullmatch(value)
    if not match:
        return None
    name, inner = match.groups()
    split = _split_function_args(inner)
    if split is None:
        return None
    parts, alpha_text = split
    if alpha_text is not None:
        alpha = _component(alpha_text, 1.0)
        if alpha is None or alpha < 1:
            return None
    if name.startswith("rgb"):
        channels = [_component(part, 255.0) for part in parts]
        if any(channel is None for channel in channels):
            return None
        red, green, blue = (float(channel or 0) / 255 for channel in channels)
        return _to_hex((red, green, blue))
    if name.startswith("hsl"):
        hue = _hue(parts[0])
        saturation = _component(parts[1].removesuffix("%") + "%", 1.0)
        light = _component(parts[2].removesuffix("%") + "%", 1.0)
        if hue is None or saturation is None or light is None:
            return None
        return _to_hex(
            colorsys.hls_to_rgb(hue % 360 / 360, _unit(light), _unit(saturation))
        )
    lightness = _component(parts[0], 1.0)
    chroma = _component(parts[1], 0.4)
    hue = _hue(parts[2])
    if lightness is None or chroma is None or hue is None:
        return None
    return oklch_to_hex(lightness, chroma, hue)


def _dtcg_color(value: object) -> str | None:
    if isinstance(value, str):
        return parse_color(value)
    if not isinstance(value, dict):
        return None
    alpha = _as_float(value.get("alpha", 1))
    if alpha is None or alpha < 1:
        return None
    space = value.get("colorSpace")
    components = value.get("components")
    if (
        space in ("srgb", "oklch")
        and isinstance(components, list)
        and len(components) == 3
    ):
        numbers = [n for n in map(_as_float, components) if n is not None]
        if len(numbers) == 3:
            if space == "oklch":
                return oklch_to_hex(*numbers)
            if all(0 <= n <= 1 for n in numbers):
                return _to_hex((numbers[0], numbers[1], numbers[2]))
            return None
    hex_value = value.get("hex")
    if isinstance(hex_value, str) and len(hex_value) == 7:
        return parse_color(hex_value)
    return None


def _number(value: object) -> str | None:
    if isinstance(value, str):
        number = _finite(value.strip()) if len(value) <= MAX_VALUE_CHARS else None
    else:
        number = _as_float(value)
    return None if number is None else _format_number(number)


def _dimension(value: object) -> str | None:
    if isinstance(value, dict):
        number = value.get("value")
        unit = value.get("unit", "")
        if not isinstance(unit, str) or (
            unit and not re.fullmatch(r"[A-Za-z%]{1,8}", unit)
        ):
            return None
        formatted = _number(number)
        return None if formatted is None else formatted + unit
    if isinstance(value, str):
        match = DIMENSION_PATTERN.fullmatch(value.strip())
        number = _number(match.group(1)) if match else None
        if match is None or number is None:
            return None
        return number + (match.group(2) or "")
    return _number(value)


def _font(value: object) -> str | None:
    if isinstance(value, str):
        families = value.split(",")[:4]
    elif isinstance(value, list):
        families = value[:4]
    else:
        return None
    kept = []
    for family in families:
        if not isinstance(family, str):
            return None
        name = family.strip()
        if len(name) >= 2 and name[0] == name[-1] and name[0] in "\"'":
            name = name[1:-1].strip()
        if not FAMILY_PATTERN.fullmatch(name):
            return None
        kept.append(name)
    return ", ".join(kept) if kept else None


def _is_font_name(name: str) -> bool:
    lowered = name.lower()
    return "font" in lowered and not any(word in lowered for word in NOT_FONT_WORDS)


def typed_value(
    name: str, declared: str | None, value: object
) -> tuple[str, str] | None:
    """Return (type, normalized value), or None when the value is not read."""
    readers = {
        "color": _dtcg_color,
        "dimension": _dimension,
        "number": _number,
        "fontFamily": _font,
    }
    if isinstance(value, str) and len(value) > MAX_VALUE_CHARS:
        return None
    if declared is not None:
        reader = readers.get(declared)
        result = reader(value) if reader else None
        return None if result is None else (declared, result)
    color = _dtcg_color(value)
    if color is not None:
        return "color", color
    dimension = _dimension(value)
    if dimension is not None:
        unitless = _finite(dimension) is not None
        return ("number" if unitless else "dimension"), dimension
    if _is_font_name(name):
        font = _font(value)
        if font is not None:
            return "fontFamily", font
    return None


# --- token collection ---------------------------------------------------------


@dataclass(eq=False)
class Entry:
    name: str
    declared: str | None = None
    light: object = None
    dark: object = None
    # Cascade key of the declaration that set each value (CSS only); shared is
    # the light declaration that also applies in dark.
    light_key: Key | None = None
    dark_key: Key | None = None
    shared: object = None
    shared_key: Key | None = None
    # (type, light value, dark value) once read; None when unreadable.
    typed: tuple[str, str | None, str | None] | None = None
    used: bool = False


@dataclass
class Collection:
    order: list[Entry] = field(default_factory=list)
    by_name: dict[str, Entry] = field(default_factory=dict)
    dropped: int = 0
    # CSS only: each layer's index among its siblings, how many children each
    # layer has, and a declaration count.
    layers: dict[tuple[str, ...], int] = field(default_factory=dict)
    children: dict[tuple[str, ...], int] = field(default_factory=dict)
    declarations: int = 0


def resolve(
    collection: Collection,
    pattern: re.Pattern[str],
    entry: Entry,
    mode: Literal["light", "dark"],
) -> tuple[object, str | None] | None:
    """Follow whole-value references to a depth of 16; cycles and longer chains fail.

    In dark mode each token in the chain gives its dark value when it has one.
    """
    value = entry.dark if mode == "dark" and entry.dark is not None else entry.light
    declared = entry.declared
    seen = {entry.name}
    for _ in range(MAX_REFERENCE_DEPTH + 1):
        if not isinstance(value, str) or len(value) > MAX_VALUE_CHARS:
            return value, declared
        match = pattern.fullmatch(value)
        if match is None:
            return value, declared
        name = match.group(1)
        target = collection.by_name.get(name)
        if target is None or target.name in seen:
            return None
        seen.add(target.name)
        declared = declared or target.declared
        value = (
            target.dark if mode == "dark" and target.dark is not None else target.light
        )
        if value is None:
            return None
    return None


def _too_deep(text: str) -> bool:
    depth, in_string, escaped = 0, False, False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                return True
        elif char in "]}":
            depth -= 1
    return False


def collect_dtcg(text: str) -> Collection:
    if _too_deep(text):
        raise Failure(PARSE_LINE)
    try:
        document = json.loads(text, parse_int=float)
    except (ValueError, RecursionError) as exc:
        raise Failure(PARSE_LINE) from exc
    if not isinstance(document, dict):
        raise Failure(FORMAT_LINE)
    collection = Collection()
    stack: list[tuple[dict, tuple[str, ...], str | None]] = [(document, (), None)]
    while stack:
        node, path, inherited = stack.pop()
        if len(path) > MAX_NESTING:
            raise Failure(PARSE_LINE)
        own_type = node.get("$type")
        declared = own_type if isinstance(own_type, str) else inherited
        if path and "$value" in node:
            name = ".".join(path)
            if not NAME_PATTERN.fullmatch(name) or name in collection.by_name:
                collection.dropped += 1
                continue
            entry = Entry(name=name, declared=declared, light=node["$value"])
            collection.order.append(entry)
            collection.by_name[name] = entry
            continue
        children = [
            (key, child)
            for key, child in node.items()
            if isinstance(key, str)
            and not key.startswith("$")
            and isinstance(child, dict)
        ]
        for key, child in reversed(children):
            stack.append((child, (*path, key), declared))
    return collection


def _split_selectors(prelude: str) -> list[str]:
    selectors, depth, start = [], 0, 0
    for index, char in enumerate(prelude):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char == "," and depth == 0:
            selectors.append(prelude[start:index].strip())
            start = index + 1
    selectors.append(prelude[start:].strip())
    return selectors


def _compound(
    selector: str, inner: bool = False
) -> tuple[bool, bool, bool, Specificity] | None:
    """One compound selector as (root, dark, excludes dark, specificity); None when it is not read.

    A combinator, a pseudo-element or a functional pseudo-class other than
    :not() makes the selector unread, and so does one that is neither on the
    root element nor only a dark class or attribute.
    """
    root = dark = excludes_dark = other = False
    ids = classes = types = 0
    index = 0
    while index < len(selector):
        match = SIMPLE_SELECTOR.match(selector, index)
        if match is None:
            return None
        index = match.end()
        if match.group("type"):
            if match.start() != 0:
                return None
            if match.group("type") == "html":
                root, types = True, types + 1
            elif match.group("type") != "*":
                return None
        elif match.group("id"):
            ids, other = ids + 1, True
        elif match.group("attr"):
            classes += 1
            if DARK_ATTRIBUTE.fullmatch(match.group(0)):
                dark = True
            else:
                other = True
        elif match.group("cls"):
            classes += 1
            if match.group("cls") == "dark":
                dark = True
            else:
                other = True
        elif match.group("inner") is not None:
            argument = _compound(match.group("inner").strip(), inner=True)
            if match.group("pseudo") != "not" or argument is None:
                return None
            excludes_dark = excludes_dark or argument[1]
            ids += argument[3][0]
            classes += argument[3][1]
            types += argument[3][2]
        else:
            classes += 1
            if match.group("pseudo") == "root":
                root = True
            else:
                other = True
    if not inner and not root and (other or not dark):
        return None
    if inner and index == 0:
        return None
    return root, dark, excludes_dark, (ids, classes, types)


def _targets(prelude: str, dark_media: bool) -> tuple[tuple[Mode, Specificity], ...]:
    """The modes a style rule sets on the root element, each with its specificity."""
    best: dict[Mode, Specificity] = {}
    for selector in _split_selectors(prelude.lower()):
        parsed = _compound(selector)
        if parsed is None:
            continue
        _, dark, excludes_dark, specificity = parsed
        mode: Mode = (
            "dark" if dark or dark_media else "light" if excludes_dark else "both"
        )
        if mode not in best or specificity > best[mode]:
            best[mode] = specificity
    return tuple(best.items())


@dataclass(frozen=True)
class Frame:
    # Inside a style rule; a style rule nested in another is not read.
    style: bool = False
    # (mode, specificity) for each mode the declarations here apply to.
    targets: tuple[tuple[Mode, Specificity], ...] = ()
    dark_media: bool = False
    # The enclosing cascade layer by name and by index; None when unlayered.
    layer_names: tuple[str, ...] = ()
    layer: tuple[int, ...] | None = None
    # Inside an at-rule whose condition the contract does not name: not read.
    conditional: bool = False


def _layer(collection: Collection, parent: Frame, name: str) -> Frame:
    """Enter a layer, giving it the next index among its siblings on first sight.

    Layers nest no deeper than rules do, so each key and path stays short.
    """
    names, path = parent.layer_names, parent.layer or ()
    if len(names) + name.count(".") + 1 > MAX_NESTING:
        raise Failure(PARSE_LINE)
    parts = name.split(".") if name else [f"\0{len(collection.layers)}"]
    for part in parts:
        names = (*names, part)
        if names not in collection.layers:
            index = collection.children.get(names[:-1], 0)
            collection.children[names[:-1]] = index + 1
            collection.layers[names] = index
        path = (*path, collection.layers[names])
    return replace(parent, layer_names=names, layer=path)


def _frame(collection: Collection, prelude: str, parent: Frame) -> Frame:
    if len(prelude) > MAX_PRELUDE_CHARS:
        return replace(parent, style=True, targets=())
    at_rule = AT_RULE.fullmatch(prelude)
    if at_rule is None:
        if parent.style:
            return replace(parent, targets=())
        return replace(parent, style=True, targets=_targets(prelude, parent.dark_media))
    keyword, rest = at_rule.group(1).lower(), at_rule.group(2).strip()
    if keyword == "theme" and not parent.style:
        # Tailwind writes @theme variables on :root, in its first layer, theme.
        if parent.layer is None and ("theme",) not in collection.layers:
            collection.layers[("theme",)] = -1
        frame = _layer(collection, parent, "theme") if parent.layer is None else parent
        mode: Mode = "dark" if parent.dark_media else "both"
        return replace(frame, targets=((mode, (0, 1, 0)),))
    if keyword == "layer" and (not rest or LAYER_NAME.fullmatch(rest)):
        return _layer(collection, parent, rest)
    if keyword == "media" and re.sub(r"\s+", "", rest).lower() == DARK_QUERY:
        targets = tuple(("dark", specificity) for _, specificity in parent.targets)
        return replace(parent, dark_media=True, targets=targets)
    return replace(parent, conditional=True)


def _key(
    important: bool, layer: tuple[int, ...] | None, specificity: Specificity, order: int
) -> Key:
    """Cascade order: importance, then layer (reversed when important), specificity, source order."""
    if layer is None:
        layer_key: tuple[int, ...] = (0,) if important else (1,)
    else:
        # Declarations directly in a layer come after its nested layers.
        path = (*layer, LAST)
        layer_key = (1, *(-i for i in path)) if important else (0, *path)
    return (int(important), layer_key, specificity, order)


def _statement(collection: Collection, frame: Frame, statement: str) -> None:
    """`@layer a, b;` fixes the order of layers before their blocks appear."""
    at_rule = AT_RULE.fullmatch(statement)
    if at_rule is None or at_rule.group(1).lower() != "layer" or frame.conditional:
        return
    for name in at_rule.group(2).split(","):
        if LAYER_NAME.fullmatch(name.strip()):
            _layer(collection, frame, name.strip())


def _record(collection: Collection, frame: Frame, declaration: str) -> None:
    if not declaration.startswith("--"):
        return
    name, colon, value = declaration.partition(":")
    name = name.strip()
    if not colon or not NAME_PATTERN.fullmatch(name):
        collection.dropped += 1
        return
    if frame.conditional or not frame.targets:
        return
    value = value.strip()
    important_match = IMPORTANT.search(value)
    if important_match:
        value = value[: important_match.start()].strip()
    entry = collection.by_name.get(name)
    if entry is None:
        entry = collection.by_name[name] = Entry(name=name)
        collection.order.append(entry)
    collection.declarations += 1
    for mode, specificity in frame.targets:
        key = _key(
            bool(important_match), frame.layer, specificity, collection.declarations
        )
        if mode == "dark":
            if entry.dark_key is None or key > entry.dark_key:
                entry.dark, entry.dark_key = value, key
            continue
        if entry.light_key is None or key > entry.light_key:
            entry.light, entry.light_key = value, key
        if mode == "both" and (entry.shared_key is None or key > entry.shared_key):
            entry.shared, entry.shared_key = value, key


def collect_css(text: str) -> Collection:
    """One pass over the text, tracking comments, strings and a stack of rule preludes."""
    collection = Collection()
    frames: list[Frame] = []
    buffer: list[str] = []
    parens = 0
    index, length = 0, len(text)
    while index < length:
        char = text[index]
        if char == "/" and index + 1 < length and text[index + 1] == "*":
            end = text.find("*/", index + 2)
            if end == -1:
                raise Failure(PARSE_LINE)
            buffer.append(" ")
            index = end + 2
            continue
        if char in "\"'":
            end = index + 1
            while end < length and text[end] != char:
                if text[end] == "\n":
                    raise Failure(PARSE_LINE)
                end += 2 if text[end] == "\\" else 1
            if end >= length:
                raise Failure(PARSE_LINE)
            buffer.append(text[index : end + 1])
            index = end + 1
            continue
        if char == "(":
            parens += 1
            if parens > MAX_NESTING:
                raise Failure(PARSE_LINE)
            buffer.append(char)
        elif char == ")":
            parens = max(parens - 1, 0)
            buffer.append(char)
        elif parens:
            buffer.append(char)
        elif char == "{":
            prelude = "".join(buffer).strip()
            buffer = []
            if len(frames) >= MAX_NESTING:
                raise Failure(PARSE_LINE)
            frames.append(
                _frame(collection, prelude, frames[-1] if frames else Frame())
            )
        elif char in ";}":
            statement = "".join(buffer).strip()
            frame = frames[-1] if frames else Frame()
            if statement.startswith("@"):
                _statement(collection, frame, statement)
            elif frames:
                _record(collection, frame, statement)
            buffer = []
            if char == "}":
                if not frames:
                    raise Failure(PARSE_LINE)
                frames.pop()
        else:
            buffer.append(char)
        index += 1
    if frames or parens:
        raise Failure(PARSE_LINE)
    for entry in collection.order:
        # A light declaration applies in dark too unless its selector excludes
        # the dark marker, and wins there when it ranks higher.
        if entry.shared_key is None:
            continue
        if entry.dark_key is not None:
            if entry.shared_key > entry.dark_key:
                entry.dark = entry.shared
        elif entry.shared_key != entry.light_key:
            entry.dark = entry.shared
    return collection


# --- read ---------------------------------------------------------------------


def _role_names(key: str, format_name: str) -> tuple[list[str], list[str]]:
    if format_name == "dtcg":
        return [f"role.light.{key}", f"role.{key}"], [f"role.dark.{key}"]
    return [f"--role-{key}", f"--{key}", f"--color-{key}"], []


def _type_entry(entry: Entry, collection: Collection, pattern: re.Pattern[str]) -> None:
    light = (
        resolve(collection, pattern, entry, "light")
        if entry.light is not None
        else None
    )
    # A token with no dark declaration of its own still has a dark value when
    # its reference chain reaches one, as the browser resolves it.
    dark = (
        resolve(collection, pattern, entry, "dark")
        if entry.dark is not None or entry.light is not None
        else None
    )
    try:
        light_typed = typed_value(entry.name, light[1], light[0]) if light else None
        dark_typed = typed_value(entry.name, dark[1], dark[0]) if dark else None
    except (OverflowError, ValueError):
        return
    if entry.dark is None and dark_typed == light_typed:
        dark_typed = None
    first = light_typed or dark_typed
    if first is not None:
        kind = first[0]
        entry.typed = (
            kind,
            light_typed[1] if light_typed else None,
            dark_typed[1] if dark_typed and dark_typed[0] == kind else None,
        )


def _first(collection: Collection, names: list[str]) -> Entry | None:
    return next((collection.by_name[n] for n in names if n in collection.by_name), None)


def read_tokens(text: str, rel: str) -> dict:
    if rel.lower().endswith(".json"):
        format_name, pattern = "dtcg", DTCG_ALIAS
        collection = collect_dtcg(text)
    else:
        format_name, pattern = "css", CSS_VAR
        collection = collect_css(text)
    for entry in collection.order:
        _type_entry(entry, collection, pattern)

    roles: dict[str, dict[str, str | None]] = {}
    for key in ROLE_KEYS:
        light_names, dark_names = _role_names(key, format_name)
        light_entry = _first(collection, light_names)
        light_value = light_entry.typed if light_entry else None
        if light_entry is None or light_value is None or light_value[0] != "color":
            continue
        if light_value[1] is None:
            continue
        dark_hex = light_value[2]
        dark_entry = _first(collection, dark_names)
        if (
            dark_entry is not None
            and dark_entry.typed
            and dark_entry.typed[0] == "color"
        ):
            dark_hex = dark_entry.typed[1]
            dark_entry.used = True
        roles[key] = {
            "light": light_value[1],
            "dark": dark_hex,
            "token": light_entry.name,
        }
        light_entry.used = True

    tokens: list[dict[str, str | None]] = []
    skipped_names: list[str] = []
    skipped = collection.dropped
    truncated = 0
    for entry in collection.order:
        if entry.used:
            continue
        if entry.typed is None:
            skipped += 1
            if len(skipped_names) < MAX_SKIPPED_NAMES:
                skipped_names.append(entry.name)
            continue
        if len(tokens) >= MAX_TOKENS:
            truncated += 1
            continue
        kind, light_value, dark_value = entry.typed
        tokens.append(
            {"name": entry.name, "type": kind, "light": light_value, "dark": dark_value}
        )

    return {
        "contract": CONTRACT_VERSION,
        "file": rel,
        "format": format_name,
        "roles": roles,
        "tokens": tokens,
        "skipped": {"count": skipped, "names": skipped_names},
        "truncated": truncated,
    }


# --- contrast -----------------------------------------------------------------


def _cells(line: str) -> list[str]:
    body = line.strip()
    body = body.removeprefix("|")
    parts = body.split("|", MAX_TABLE_COLUMNS)
    return [part[:MAX_CELL_CHARS].strip() for part in parts[:MAX_TABLE_COLUMNS]]


def _role_key(label: str) -> str:
    return "-".join(label.replace("(", " ").replace(")", " ").lower().split())


def _first_color(cell: str) -> str | None:
    for match in CELL_COLOR.finditer(cell):
        color = parse_color(match.group(0))
        if color is not None:
            return color
    return None


def _cell_state(cell: str | None, dark: bool) -> tuple[str | None, str]:
    """Return (hex, reason); the reason applies when hex is None."""
    if cell is None or not cell.strip():
        return None, "no dark value" if dark else "placeholder"
    text = cell.strip()
    lowered = text.lower()
    if lowered.startswith("tbd") or (text.startswith("[") and text.endswith("]")):
        return None, "placeholder"
    color = _first_color(text)
    return (color, "") if color else (None, "unreadable")


def _table_rows(lines: list[str], heading: str) -> tuple[list[list[str]], list[str]]:
    start = next((i for i, line in enumerate(lines) if line.strip() == heading), None)
    if start is None:
        return [], []
    table: list[str] = []
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if stripped.startswith("|"):
            table.append(stripped)
        elif table or stripped.startswith("#"):
            break
    if len(table) < 2:
        return [], []
    header = [cell.lower() for cell in _cells(table[0])]
    return [_cells(line) for line in table[2:]], header


def _luminance(hex_value: str) -> float:
    total = 0.0
    for weight, offset in ((0.2126, 1), (0.7152, 3), (0.0722, 5)):
        channel = int(hex_value[offset : offset + 2], 16) / 255
        linear = (
            channel / 12.92
            if channel <= 0.04045
            else ((channel + 0.055) / 1.055) ** 2.4
        )
        total += weight * linear
    return total


def contrast_ratio(foreground: str, background: str) -> float:
    first, second = _luminance(foreground), _luminance(background)
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)


def contrast_section(text: str) -> str:
    lines = text.split("\n")
    light: dict[str, tuple[str | None, str]] = {}
    dark: dict[str, tuple[str | None, str]] = {}
    has_dark = False
    for heading in ("### Core Colors", "### Semantic Colors"):
        rows, header = _table_rows(lines, heading)
        if "role" not in header or "value" not in header:
            continue
        role_at, value_at = header.index("role"), header.index("value")
        dark_at = header.index("dark") if "dark" in header else None
        has_dark = has_dark or dark_at is not None
        for row in rows:
            if len(row) <= max(role_at, value_at):
                continue
            key = _role_key(row[role_at])
            if key not in ROLE_KEYS or key in light:
                continue
            light[key] = _cell_state(row[value_at], dark=False)
            if dark_at is not None:
                dark[key] = _cell_state(
                    row[dark_at] if len(row) > dark_at else None, dark=True
                )
    if not any(state[0] for state in (*light.values(), *dark.values())):
        raise Failure(FORMAT_LINE)

    rows_out: list[str] = []
    themes = (("light", light), ("dark", dark)) if has_dark else (("light", light),)
    for theme, states in themes:
        for foreground, background, required in CONTRAST_PAIRS:
            fg = states.get(foreground, (None, ""))[0]
            bg = states.get(background, (None, ""))[0]
            if fg is None or bg is None:
                continue
            ratio = contrast_ratio(fg, bg)
            status = "pass" if ratio >= required else "fail"
            rows_out.append(
                f"| {foreground} on {background} | {theme} | {fg} | {bg} | "
                f"{ratio:.2f} | {required:g} | {status} |"
            )

    paired = {role for pair in CONTRAST_PAIRS for role in pair[:2]}
    missing: list[str] = []
    for key in ROLE_KEYS:
        if key not in paired:
            continue
        light_state = light.get(key, (None, "unreadable"))
        if light_state[0] is None:
            missing.append(f"{key} ({light_state[1]})")
        if has_dark:
            dark_state = dark.get(key, (None, "no dark value"))
            if dark_state[0] is None:
                missing.append(f"{key} (dark: {dark_state[1]})")

    out = [
        "### Contrast",
        "",
        "| Pair | Theme | Foreground | Background | Ratio | Required | Status |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        *rows_out,
    ]
    if missing:
        out += ["", "Not computed: " + ", ".join(missing) + "."]
    out += ["", NOTE_LINE]
    return "\n".join(out) + "\n"


# --- entry point --------------------------------------------------------------


def run(argv: list[str]) -> str:
    command, root, given = parse_args(argv)
    full, rel = resolve_path(root, given)
    suffixes = (".json", ".css") if command == "read" else (".md",)
    suffix = os.path.splitext(rel)[1].lower()
    if suffix not in suffixes or os.path.splitext(full)[1].lower() != suffix:
        raise Failure(FORMAT_LINE)
    text = decode(read_bytes(os.path.realpath(root), full))
    if command == "read":
        return json.dumps(read_tokens(text, rel), indent=2) + "\n"
    return contrast_section(text)


def main(argv: list[str] | None = None) -> int:
    try:
        output = run(sys.argv[1:] if argv is None else argv)
    except Failure as failure:
        sys.stderr.write(failure.line + "\n")
        return 2
    except Exception:
        sys.stderr.write(PARSE_LINE + "\n")
        return 2
    sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
