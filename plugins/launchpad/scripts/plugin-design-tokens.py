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

import json
import math
import os
import posixpath
import re
import stat
import sys
from dataclasses import dataclass, field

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
MAX_VALUE_CHARS = 1000
MAX_PRELUDE_CHARS = 2000
MAX_CELL_CHARS = 200
MAX_TABLE_COLUMNS = 12

PATH_PATTERN = re.compile(r"[A-Za-z0-9_@./-]{1,200}")
NAME_PATTERN = re.compile(r"(?:--)?[A-Za-z0-9_.-]{1,80}")
NUMBER_PATTERN = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
DIMENSION_PATTERN = re.compile(
    r"([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)([A-Za-z%]{1,8})?"
)
FAMILY_PATTERN = re.compile(r"[A-Za-z0-9 -]{1,40}")
FUNCTION_PATTERN = re.compile(r"(rgba?|hsla?|oklch)\(([^()]*)\)")
DTCG_ALIAS = re.compile(r"\{([A-Za-z0-9_.-]{1,80})\}")
CSS_VAR = re.compile(r"var\(\s*(--[A-Za-z0-9_.-]{1,80})\s*\)")
CELL_COLOR = re.compile(
    r"#[0-9A-Fa-f]{3,8}(?![0-9A-Za-z])|(?:rgba?|hsla?|oklch)\([^()]{0,120}\)",
    re.IGNORECASE,
)
ROOT_SELECTOR = re.compile(r"(?::root|html)(?:[.:\[][^\s>+~]*)?")
DARK_CLASS = re.compile(r"\.dark(?![\w-])")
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
    rel = os.path.relpath(given, root) if os.path.isabs(given) else given
    if not PATH_PATTERN.fullmatch(rel) or rel.startswith("-") or ".." in rel.split("/"):
        raise Failure(PATH_LINE)
    rel = posixpath.normpath(rel)
    full = os.path.realpath(os.path.join(root, rel))
    if full == root or os.path.commonpath([root, full]) != root:
        raise Failure(PATH_LINE)
    return full, rel


def read_bytes(full: str) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(full, flags)
    except OSError as exc:
        raise Failure(PATH_LINE) from exc
    chunks: list[bytes] = []
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Failure(PATH_LINE)
        remaining = MAX_BYTES + 1
        while remaining > 0:
            chunk = os.read(fd, min(remaining, 65536))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
    finally:
        os.close(fd)
    data = b"".join(chunks)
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
    if not NUMBER_PATTERN.fullmatch(text):
        return None
    number = float(text)
    return number if math.isfinite(number) else None


def _format_number(number: float) -> str:
    if number.is_integer() and abs(number) < 1e15:
        return str(int(number))
    return f"{number:.6g}"


def _to_hex(channels: tuple[float, float, float]) -> str:
    out = []
    for channel in channels:
        value = int(math.floor(min(max(channel, 0.0), 1.0) * 255 + 0.5))
        out.append(f"{value:02x}")
    return "#" + "".join(out)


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
    linear = min(max(linear, 0.0), 1.0)
    if linear <= 0.0031308:
        return 12.92 * linear
    return 1.055 * linear ** (1 / 2.4) - 0.055


def oklch_to_hex(lightness: float, chroma: float, hue: float) -> str:
    """OKLCH to sRGB hex; each linear channel is clamped to 0 to 1 before encoding."""
    radians = math.radians(hue)
    a = chroma * math.cos(radians)
    b = chroma * math.sin(radians)
    l_ = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    red = 4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_
    green = -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_
    blue = -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_
    return _to_hex((_srgb_encode(red), _srgb_encode(green), _srgb_encode(blue)))


def _hsl_to_rgb(
    hue: float, saturation: float, light: float
) -> tuple[float, float, float]:
    hue = (hue % 360) / 360
    saturation = min(max(saturation, 0.0), 1.0)
    light = min(max(light, 0.0), 1.0)
    q = (
        light * (1 + saturation)
        if light < 0.5
        else light + saturation - light * saturation
    )
    p = 2 * light - q

    def channel(t: float) -> float:
        t %= 1
        if t < 1 / 6:
            return p + (q - p) * 6 * t
        if t < 1 / 2:
            return q
        if t < 2 / 3:
            return p + (q - p) * (2 / 3 - t) * 6
        return p

    return channel(hue + 1 / 3), channel(hue), channel(hue - 1 / 3)


def parse_color(text: str) -> str | None:
    """Return six-digit lowercase hex for #rgb, #rrggbb, rgb(), hsl() or oklch()."""
    value = text.strip().lower()
    if len(value) > MAX_CELL_CHARS:
        return None
    if value.startswith("#"):
        digits = value[1:]
        if len(digits) in (3, 6) and all(c in "0123456789abcdef" for c in digits):
            return "#" + (
                digits if len(digits) == 6 else "".join(c * 2 for c in digits)
            )
        return None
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
        return _to_hex(_hsl_to_rgb(hue, saturation, light))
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
    alpha = value.get("alpha", 1)
    if isinstance(alpha, bool) or not isinstance(alpha, int | float) or not alpha >= 1:
        return None
    space = value.get("colorSpace")
    components = value.get("components")
    if (
        space in ("srgb", "oklch")
        and isinstance(components, list)
        and len(components) == 3
    ):
        numbers = [
            float(c)
            for c in components
            if isinstance(c, int | float)
            and not isinstance(c, bool)
            and math.isfinite(c)
        ]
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
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return _format_number(float(value)) if math.isfinite(value) else None
    if isinstance(value, str):
        number = _finite(value.strip())
        return None if number is None else _format_number(number)
    return None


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
        if not match:
            return None
        number = float(match.group(1))
        if not math.isfinite(number):
            return None
        return _format_number(number) + (match.group(2) or "")
    return _number(value)


def _font(value: object) -> str | None:
    if isinstance(value, str):
        families = value.split(",")
    elif isinstance(value, list) and all(isinstance(item, str) for item in value):
        families = list(value)
    else:
        return None
    kept = []
    for family in families[:4]:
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
    if declared is not None:
        reader = readers.get(declared)
        result = reader(value) if reader else None
        return None if result is None else (declared, result)
    color = _dtcg_color(value)
    if color is not None:
        return "color", color
    if isinstance(value, int | float) and not isinstance(value, bool):
        number = _number(value)
        return None if number is None else ("number", number)
    dimension = _dimension(value) if isinstance(value, str | dict) else None
    if dimension is not None:
        unitless = _finite(dimension) is not None
        return ("number" if unitless else "dimension"), dimension
    if _is_font_name(name):
        font = _font(value)
        if font is not None:
            return "fontFamily", font
    return None


# --- token collection ---------------------------------------------------------


@dataclass
class Entry:
    name: str
    declared: str | None = None
    light: object = None
    dark: object = None


@dataclass
class Collection:
    order: list[Entry] = field(default_factory=list)
    by_name: dict[str, Entry] = field(default_factory=dict)
    others: list[Entry] = field(default_factory=list)
    others_by_name: dict[str, Entry] = field(default_factory=dict)
    unnamed_skips: int = 0


class Resolver:
    """Follows whole-value references to a depth of 16; cycles and longer chains fail."""

    def __init__(self, collection: Collection, pattern: re.Pattern[str]) -> None:
        self.collection = collection
        self.pattern = pattern

    def target(self, name: str) -> Entry | None:
        return self.collection.by_name.get(name) or self.collection.others_by_name.get(
            name
        )

    def resolve(self, entry: Entry, mode: str) -> tuple[object, str | None] | None:
        value = entry.dark if mode == "dark" else entry.light
        declared = entry.declared
        seen = {entry.name}
        for _ in range(MAX_REFERENCE_DEPTH + 1):
            match = self.pattern.fullmatch(value) if isinstance(value, str) else None
            if match is None:
                return value, declared
            target = self.target(match.group(1))
            if target is None or target.name in seen:
                return None
            seen.add(target.name)
            declared = declared or target.declared
            value = (
                target.dark
                if mode == "dark" and target.dark is not None
                else target.light
            )
            if value is None:
                return None
        return None


def collect_dtcg(text: str) -> Collection:
    try:
        document = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise Failure(PARSE_LINE) from exc
    if not isinstance(document, dict):
        raise Failure(FORMAT_LINE)
    collection = Collection()
    stack: list[tuple[dict, tuple[str, ...], str | None]] = [(document, (), None)]
    while stack:
        node, path, inherited = stack.pop()
        own_type = node.get("$type")
        declared = own_type if isinstance(own_type, str) else inherited
        if path and "$value" in node:
            name = ".".join(path)
            if not NAME_PATTERN.fullmatch(name):
                collection.unnamed_skips += 1
                continue
            entry = Entry(name=name, declared=declared, light=node["$value"])
            collection.order.append(entry)
            collection.by_name.setdefault(name, entry)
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


def _without_not(selector: str) -> str:
    out, depth, index = [], 0, 0
    while index < len(selector):
        if depth == 0 and selector.startswith(":not(", index):
            depth, index = 1, index + 5
            continue
        char = selector[index]
        if depth:
            depth += 1 if char == "(" else -1 if char == ")" else 0
        else:
            out.append(char)
        index += 1
    return "".join(out)


@dataclass(frozen=True)
class Frame:
    theme: bool = False
    dark: bool = False
    root: bool = False


def _frame(prelude: str, parent: Frame) -> Frame:
    if len(prelude) > MAX_PRELUDE_CHARS:
        return Frame(theme=parent.theme, dark=parent.dark)
    if prelude.startswith("@"):
        keyword = prelude.split(None, 1)[0].lower()
        if keyword == "@theme":
            return Frame(theme=True, dark=parent.dark, root=parent.root)
        if keyword == "@media":
            query = re.sub(r"\s+", "", prelude[6:]).lower()
            dark = parent.dark or query == "(prefers-color-scheme:dark)"
            return Frame(theme=parent.theme, dark=dark, root=parent.root)
        return parent
    selectors = _split_selectors(prelude)
    root = any(ROOT_SELECTOR.fullmatch(selector.lower()) for selector in selectors)
    dark = parent.dark or any(
        DARK_CLASS.search(_without_not(s)) or DARK_ATTRIBUTE.search(_without_not(s))
        for s in selectors
    )
    return Frame(theme=parent.theme, dark=bool(dark), root=root)


def _record(collection: Collection, frame: Frame, declaration: str) -> None:
    if not declaration.startswith("--"):
        return
    name, colon, value = declaration.partition(":")
    name = name.strip()
    if not colon or not NAME_PATTERN.fullmatch(name):
        collection.unnamed_skips += 1
        return
    value = value.strip()
    if value.lower().endswith("!important"):
        value = value[: -len("!important")].strip()
    eligible = frame.theme or frame.dark or frame.root
    mode = "dark" if frame.dark else "light"
    if eligible:
        entry = collection.by_name.get(name)
        if entry is None:
            entry = Entry(name=name)
            collection.by_name[name] = entry
            collection.order.append(entry)
    else:
        if name in collection.others_by_name:
            return
        entry = Entry(name=name)
        collection.others_by_name[name] = entry
        collection.others.append(entry)
        collection.order.append(entry)
    if mode == "dark":
        entry.dark = value
    else:
        entry.light = value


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
            frames.append(_frame(prelude, frames[-1] if frames else Frame()))
        elif char in ";}":
            if frames:
                _record(collection, frames[-1], "".join(buffer).strip())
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
    return collection


# --- read ---------------------------------------------------------------------


def _role_names(key: str, format_name: str) -> tuple[list[str], list[str]]:
    if format_name == "dtcg":
        return [f"role.light.{key}", f"role.{key}"], [f"role.dark.{key}"]
    return [f"--role-{key}", f"--{key}", f"--color-{key}"], []


def read_tokens(text: str, rel: str) -> dict:
    lowered = rel.lower()
    if lowered.endswith(".json"):
        format_name, pattern = "dtcg", DTCG_ALIAS
        collection = collect_dtcg(text)
    elif lowered.endswith(".css"):
        format_name, pattern = "css", CSS_VAR
        collection = collect_css(text)
    else:
        raise Failure(FORMAT_LINE)
    resolver = Resolver(collection, pattern)

    values: dict[int, tuple[str, str | None, str | None] | None] = {}
    for entry in collection.order:
        light = resolver.resolve(entry, "light") if entry.light is not None else None
        dark = resolver.resolve(entry, "dark") if entry.dark is not None else None
        light_typed = typed_value(entry.name, light[1], light[0]) if light else None
        dark_typed = typed_value(entry.name, dark[1], dark[0]) if dark else None
        if light_typed is None and dark_typed is None:
            values[id(entry)] = None
            continue
        kind = (light_typed or dark_typed or ("", ""))[0]
        values[id(entry)] = (
            kind,
            light_typed[1] if light_typed else None,
            dark_typed[1] if dark_typed and dark_typed[0] == kind else None,
        )

    roles: dict[str, dict[str, str | None]] = {}
    used: set[int] = set()
    for key in ROLE_KEYS:
        light_names, dark_names = _role_names(key, format_name)
        light_entry = next(
            (collection.by_name[n] for n in light_names if n in collection.by_name),
            None,
        )
        if light_entry is None:
            continue
        light_value = values.get(id(light_entry))
        if light_value is None or light_value[0] != "color" or light_value[1] is None:
            continue
        dark_hex = light_value[2]
        dark_entry = next(
            (collection.by_name[n] for n in dark_names if n in collection.by_name), None
        )
        if dark_entry is not None:
            dark_value = values.get(id(dark_entry))
            if dark_value is not None and dark_value[0] == "color":
                dark_hex = dark_value[1]
                used.add(id(dark_entry))
        roles[key] = {
            "light": light_value[1],
            "dark": dark_hex,
            "token": light_entry.name,
        }
        used.add(id(light_entry))

    tokens: list[dict[str, str | None]] = []
    skipped_names: list[str] = []
    skipped = collection.unnamed_skips
    truncated = 0
    for entry in collection.order:
        if id(entry) in used:
            continue
        value = values.get(id(entry))
        if value is None:
            skipped += 1
            if len(skipped_names) < MAX_SKIPPED_NAMES:
                skipped_names.append(entry.name)
            continue
        if len(tokens) >= MAX_TOKENS:
            truncated += 1
            continue
        tokens.append(
            {"name": entry.name, "type": value[0], "light": value[1], "dark": value[2]}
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


def contrast_section(text: str, rel: str) -> str:
    if not rel.lower().endswith(".md"):
        raise Failure(FORMAT_LINE)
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
    text = decode(read_bytes(full))
    if command == "read":
        return json.dumps(read_tokens(text, rel), indent=2) + "\n"
    return contrast_section(text, rel)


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
