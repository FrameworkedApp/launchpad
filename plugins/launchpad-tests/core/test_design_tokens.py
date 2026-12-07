"""Behavior of plugin-design-tokens.py: the token reader and the contrast check."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "launchpad" / "scripts" / "plugin-design-tokens.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "design_system"
CONTRACT = (
    Path(__file__).resolve().parents[2] / "launchpad"
    / "skills"
    / "lp-frontend-design"
    / "references"
    / "design-system-contract.md"
)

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

PATH_LINE = "plugin-design-tokens: path refused (a regular file inside the repository, named with letters, digits and _ @ . / - only)"
SIZE_LINE = "plugin-design-tokens: file too large (over 1,000,000 bytes)"
ENCODING_LINE = "plugin-design-tokens: file is not UTF-8"
PARSE_LINE = "plugin-design-tokens: file could not be parsed"
FORMAT_LINE = "plugin-design-tokens: no content in a supported format"

LIMIT_SECONDS = 10
HOSTILE_SIZE = 1_000_000


def _run(*args: str, root: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=LIMIT_SECONDS,
        cwd=root,
        env=env,
        check=False,
    )


def _read(root: Path, rel: str) -> dict:
    result = _run("read", "--repo-root", str(root), rel, root=root)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    return json.loads(result.stdout)


def _read_text(tmp_path: Path, name: str, text: str) -> dict:
    (tmp_path / name).write_text(text, encoding="utf-8")
    return _read(tmp_path, name)


def _contrast(root: Path, rel: str) -> subprocess.CompletedProcess[str]:
    return _run("contrast", "--repo-root", str(root), rel, root=root)


def _fixture_root(tmp_path: Path) -> Path:
    shutil.copytree(FIXTURES, tmp_path / "tokens")
    return tmp_path


def _token(data: dict, name: str) -> dict:
    matches = [token for token in data["tokens"] if token["name"] == name]
    assert len(matches) == 1, (name, matches)
    return matches[0]


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("plugin_design_tokens", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# --- read: DTCG -------------------------------------------------------------

BRAND_ROLES = {
    "primary": ("#1a73e8", "#8ab4f8"),
    "secondary": ("#5f6368", "#9aa0a6"),
    "accent": ("#e37400", "#fdd663"),
    "background": ("#ffffff", "#202124"),
    "surface": ("#f8f9fa", "#292a2d"),
    "text-primary": ("#202124", "#e8eaed"),
    "text-secondary": ("#5f6368", "#9aa0a6"),
    "success": ("#188038", "#81c995"),
    "warning": ("#b06000", "#fdd663"),
    "error": ("#d93025", "#f28b82"),
    "info": ("#1967d2", "#8ab4f8"),
}


def test_dtcg_roles_resolve_aliases_into_raw_scales(tmp_path: Path) -> None:
    data = _read(_fixture_root(tmp_path), "tokens/brand.tokens.json")

    assert data["contract"] == 1
    assert data["file"] == "tokens/brand.tokens.json"
    assert data["format"] == "dtcg"
    assert set(data["roles"]) == set(ROLE_KEYS)
    for key, (light, dark) in BRAND_ROLES.items():
        assert data["roles"][key]["light"] == light, key
        assert data["roles"][key]["dark"] == dark, key
        assert data["roles"][key]["token"] == f"role.light.{key}"
    assert _token(data, "color.blue.600") == {
        "name": "color.blue.600",
        "type": "color",
        "light": "#1a73e8",
        "dark": None,
    }
    assert _token(data, "radius.md")["light"] == "8px"
    assert _token(data, "radius.md")["type"] == "dimension"
    assert _token(data, "font.heading")["light"] == "Fraunces, Georgia, serif"
    assert _token(data, "font.body")["light"] == "Instrument Sans, system-ui, sans-serif"
    assert not [token for token in data["tokens"] if token["name"].startswith("role.")]
    assert data["skipped"] == {"count": 0, "names": []}
    assert data["truncated"] == 0


def test_dtcg_string_colors_and_plain_role_names(tmp_path: Path) -> None:
    data = _read(_fixture_root(tmp_path), "tokens/strings.tokens.json")

    assert set(data["roles"]) == set(ROLE_KEYS)
    for key, (light, _dark) in BRAND_ROLES.items():
        assert data["roles"][key] == {"light": light, "dark": None, "token": f"role.{key}"}
    assert data["skipped"]["names"] == ["brand.wide"]
    assert data["skipped"]["count"] == 1


def test_dtcg_reference_cycles_long_chains_and_mixed_values_are_skipped(
    tmp_path: Path,
) -> None:
    chain = {f"c{i}": {"$value": f"{{chain.c{i + 1}}}"} for i in range(17)}
    chain["c17"] = {"$value": "#123456"}
    tokens = {
        "$type": "color",
        "cycle": {"a": {"$value": "{cycle.b}"}, "b": {"$value": "{cycle.a}"}},
        "chain": chain,
        "mixed": {"two": {"$value": "{chain.c17} {chain.c16}"}},
    }
    data = _read_text(tmp_path, "refs.tokens.json", json.dumps(tokens))

    skipped = set(data["skipped"]["names"])
    assert {"cycle.a", "cycle.b", "chain.c0", "mixed.two"} <= skipped
    assert "chain.c1" not in skipped
    assert _token(data, "chain.c1")["light"] == "#123456"


# --- read: CSS --------------------------------------------------------------


def test_theme_shaped_css_matches_roles_by_name(tmp_path: Path) -> None:
    data = _read(_fixture_root(tmp_path), "tokens/theme.css")

    assert data["format"] == "css"
    assert data["roles"] == {
        "primary": {"light": "#171717", "dark": "#e5e5e5", "token": "--primary"},
        "background": {"light": "#ffffff", "dark": "#0a0a0a", "token": "--background"},
    }
    names = {token["name"] for token in data["tokens"]}
    assert {
        "--color-primary",
        "--color-background",
        "--foreground",
        "--muted",
        "--destructive",
        "--primary-foreground",
        "--brand-500",
    } <= names
    assert "--primary" not in names
    assert _token(data, "--color-primary")["light"] == "#171717"
    assert _token(data, "--foreground")["dark"] == "#fafafa"
    assert _token(data, "--radius-md") == {
        "name": "--radius-md",
        "type": "dimension",
        "light": "8px",
        "dark": None,
    }
    assert _token(data, "--font-sans")["light"] == "Geist, system-ui, sans-serif"
    assert _token(data, "--font-sans")["type"] == "fontFamily"


@pytest.mark.parametrize(
    ("selector", "light", "dark"),
    [
        (":root.dark", "#111111", "#222222"),
        (':root[data-theme="dark"]', "#111111", "#222222"),
        ("html[data-theme=dark]", "#111111", "#222222"),
        ('.dark, [data-theme="dark"]', "#111111", "#222222"),
        (".sidebar-dark", "#111111", None),
        ('[data-theme="dark-blue"]', "#111111", None),
        (":root:not(.dark)", "#222222", "#111111"),
    ],
)
def test_dark_rule_forms(tmp_path: Path, selector: str, light: str, dark: str | None) -> None:
    css = f":root {{ --primary: #111111; }}\n{selector} {{ --primary: #222222; }}\n"
    data = _read_text(tmp_path, "dark.css", css)

    assert data["roles"]["primary"] == {"light": light, "dark": dark, "token": "--primary"}


def test_dark_media_query_form(tmp_path: Path) -> None:
    css = (
        ":root { --primary: #111111; }\n"
        "@media (prefers-color-scheme: dark) {\n"
        '  :root:not([data-theme="light"]) { --primary: #222222; }\n'
        "}\n"
    )
    data = _read_text(tmp_path, "media.css", css)

    assert data["roles"]["primary"]["dark"] == "#222222"


@pytest.mark.parametrize(
    "at_rule",
    [
        "@media screen and (prefers-color-scheme: dark)",
        "@media not all and (prefers-color-scheme: dark)",
        "@media (prefers-color-scheme: light)",
        "@media (min-width: 768px)",
        "@supports (color: oklch(0 0 0))",
        "@container (min-width: 1px)",
        "@layer base",
    ],
)
def test_a_conditional_or_layered_root_does_not_replace_the_base_value(
    tmp_path: Path, at_rule: str
) -> None:
    css = f":root {{ --primary: #111111; }}\n{at_rule} {{ :root {{ --primary: #222222; }} }}\n"
    data = _read_text(tmp_path, "at.css", css)

    assert data["roles"]["primary"] == {"light": "#111111", "dark": None, "token": "--primary"}


@pytest.mark.parametrize(
    "at_rule",
    ["@media (min-width: 768px)", "@supports (color: red)", "@media screen and (prefers-color-scheme: dark)"],
)
def test_a_declaration_under_an_unnamed_condition_is_not_read(tmp_path: Path, at_rule: str) -> None:
    css = f"{at_rule} {{ :root {{ --primary: #222222; }} }}\n"
    data = _read_text(tmp_path, "cond.css", css)

    assert data["roles"] == {}
    assert data["tokens"] == []


def test_the_exact_dark_query_inside_a_layer_is_still_dark(tmp_path: Path) -> None:
    css = (
        "@layer base {\n  :root { --primary: #111111; }\n"
        "  @media (prefers-color-scheme: dark) { :root { --primary: #222222; } }\n}\n"
    )
    data = _read_text(tmp_path, "layer.css", css)

    assert data["roles"]["primary"] == {"light": "#111111", "dark": "#222222", "token": "--primary"}


@pytest.mark.parametrize(
    ("css", "light"),
    [
        (":root { --primary: #111111 !important; }\n:root { --primary: #222222; }\n", "#111111"),
        (":root { --primary: #111111 !important; }\n:root { --primary: #222222 !important; }\n", "#222222"),
        ("@layer base { :root { --primary: #222222; } }\n:root { --primary: #111111; }\n", "#111111"),
        (":root { --primary: #111111 !important; }\n@layer base { :root { --primary: #222222 !important; } }\n", "#222222"),
        ("@layer base { :root { --primary: #111111 !important; } }\n:root { --primary: #222222 !important; }\n", "#111111"),
        # Declared layer order decides, not where each block appears.
        ("@layer a, b;\n@layer b { :root { --primary: #111111; } }\n@layer a { :root { --primary: #222222; } }\n", "#111111"),
        ("@layer a, b;\n@layer a { :root { --primary: #111111 !important; } }\n@layer b { :root { --primary: #222222 !important; } }\n", "#111111"),
        ("@layer a { :root { --primary: #222222; } }\n@layer b { :root { --primary: #111111; } }\n@layer a { :root { --primary: #333333; } }\n", "#111111"),
        # Within a layer, its own declarations come after its nested layers.
        ("@layer a { :root { --primary: #111111; } @layer inner { :root { --primary: #222222; } } }\n", "#111111"),
        ("@layer a.inner { :root { --primary: #222222; } }\n@layer a { :root { --primary: #111111; } }\n", "#111111"),
        # Specificity: :root beats html in either order.
        (":root { --primary: #111111; }\nhtml { --primary: #222222; }\n", "#111111"),
        # Tailwind places @theme in its first layer, below an unlayered :root.
        (":root { --primary: #111111; }\n@theme { --primary: #222222; }\n", "#111111"),
        ("@layer base { :root { --primary: #111111; } }\n@theme { --primary: #222222; }\n", "#111111"),
        # `! important` with space is still important.
        (":root { --primary: #111111 ! important; }\n:root { --primary: #222222; }\n", "#111111"),
        (":root { --primary: #111111 !IMPORTANT; }\n:root { --primary: #222222; }\n", "#111111"),
    ],
)
def test_importance_and_layers_decide_the_value(tmp_path: Path, css: str, light: str) -> None:
    data = _read_text(tmp_path, "rank.css", css)

    assert data["roles"]["primary"]["light"] == light


def test_layers_nest_no_deeper_than_rules(tmp_path: Path) -> None:
    deepest = "@layer " + ".".join(["a"] * 31) + " { :root { --primary: #111111; } }\n"
    assert _read_text(tmp_path, "deepest.css", deepest)["roles"]["primary"]["light"] == "#111111"

    nested = "@layer a {" * 31 + "@layer b.c; " + "}" * 31 + "\n"
    (tmp_path / "nested.css").write_text(nested, encoding="utf-8")
    _expect_failure(_run("read", "--repo-root", str(tmp_path), "nested.css", root=tmp_path), PARSE_LINE)


@pytest.mark.parametrize(
    ("css", "light", "dark"),
    [
        (
            ":root { --primary: #111111; }\n:root:not(.dark) { --primary: #222222; }\n"
            ".dark { --primary: #333333; }\n",
            "#222222",
            "#333333",
        ),
        (
            ":root { --primary: #111111; }\n:root:not(.dark) { --primary: #222222; }\n",
            "#222222",
            "#111111",
        ),
        (
            ':root:not([data-theme="dark"]) { --primary: #222222; }\n'
            '[data-theme="dark"] { --primary: #333333; }\n',
            "#222222",
            "#333333",
        ),
    ],
)
def test_a_rule_that_excludes_dark_applies_in_light_only(
    tmp_path: Path, css: str, light: str, dark: str
) -> None:
    data = _read_text(tmp_path, "light-only.css", css)

    assert data["roles"]["primary"] == {"light": light, "dark": dark, "token": "--primary"}


def test_a_selector_list_sets_each_mode_it_names(tmp_path: Path) -> None:
    data = _read_text(tmp_path, "list.css", ":root, .dark { --primary: #ffffff; }\n")

    assert data["roles"]["primary"] == {"light": "#ffffff", "dark": "#ffffff", "token": "--primary"}


@pytest.mark.parametrize(
    "rule",
    [
        ':root[title=".dark"]',
        ":root:not(.dark)",
        ":root:not([data-theme=\"dark\"])",
        'html[data-x=".dark"]',
    ],
)
def test_a_dark_marker_counts_only_as_a_selector(tmp_path: Path, rule: str) -> None:
    data = _read_text(tmp_path, "marker.css", f"{rule} {{ --primary: #111111; }}\n")

    assert data["roles"]["primary"] == {"light": "#111111", "dark": None, "token": "--primary"}


@pytest.mark.parametrize(
    "rule",
    [
        "@media (prefers-color-scheme: dark) { .card",
        "@media (prefers-color-scheme: dark) { :root .card",
        ".dark .card",
        ".dark > .card",
        ".card.dark",
        "#app.dark",
        ":root { .dark",
        ":root:is(.dark)",
        ":root::before",
    ],
)
def test_a_rule_off_the_root_element_is_not_read(tmp_path: Path, rule: str) -> None:
    closing = "}" * (rule.count("{") + 1)
    css = f":root {{ --primary: #111111; }}\n{rule} {{ --primary: #ff0000; {closing}\n"
    data = _read_text(tmp_path, "scope.css", css)

    assert data["roles"]["primary"] == {"light": "#111111", "dark": None, "token": "--primary"}


def test_a_dark_query_without_a_space_is_dark(tmp_path: Path) -> None:
    css = ":root { --primary: #111111; }\n@media(prefers-color-scheme:dark) { :root { --primary: #eeeeee; } }\n"
    data = _read_text(tmp_path, "tight.css", css)

    assert data["roles"]["primary"] == {"light": "#111111", "dark": "#eeeeee", "token": "--primary"}


@pytest.mark.skipif(os.open not in os.supports_dir_fd, reason="needs dir_fd opens")
def test_a_directory_swapped_for_a_link_after_the_check_is_refused(tmp_path: Path) -> None:
    module = _load_script()
    repo = tmp_path / "repo"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "tokens.css").write_text(":root { --primary: #111111; }\n", encoding="utf-8")
    repo.mkdir()
    (repo / "styles").symlink_to(outside, target_is_directory=True)
    root = os.path.realpath(repo)

    # The path as it looked when the containment check ran, now through a link.
    with pytest.raises(module.Failure) as refused:
        module.read_bytes(root, os.path.join(root, "styles", "tokens.css"))
    assert refused.value.line == PATH_LINE


@pytest.mark.parametrize(
    ("css", "dark"),
    [
        (":root { --primary: #111111 !important; }\n.dark { --primary: #444444; }\n", "#111111"),
        # Same importance, layer and specificity: the later declaration wins.
        (".dark { --primary: #444444; }\n:root { --primary: #111111; }\n", "#111111"),
        (":root { --primary: #111111; }\n.dark { --primary: #444444; }\n", "#444444"),
        # :root.dark is more specific than :root, wherever it appears.
        (":root.dark { --primary: #444444; }\n:root { --primary: #111111; }\n", "#444444"),
        (
            ":root { --primary: #111111 !important; }\n"
            ".dark { --primary: #333333 !important; }\n.dark { --primary: #444444; }\n",
            "#333333",
        ),
    ],
)
def test_importance_is_kept_per_mode(tmp_path: Path, css: str, dark: str) -> None:
    data = _read_text(tmp_path, "modes.css", css)

    assert data["roles"]["primary"] == {"light": "#111111", "dark": dark, "token": "--primary"}


@pytest.mark.parametrize(
    "dark_rule",
    [":root.dark", ".dark", ':root[data-theme="dark"]', "@media (prefers-color-scheme: dark) { :root"],
)
def test_a_reference_reaches_the_dark_value_of_its_target(tmp_path: Path, dark_rule: str) -> None:
    close = " }" if dark_rule.startswith("@media") else ""
    css = (
        ":root { --brand: #111111; --primary: var(--brand); }\n"
        f"{dark_rule} {{ --brand: #222222; }}{close}\n"
    )
    data = _read_text(tmp_path, "chain.css", css)

    assert data["roles"]["primary"] == {"light": "#111111", "dark": "#222222", "token": "--primary"}


def test_a_reference_with_no_dark_target_has_no_dark_value(tmp_path: Path) -> None:
    css = ":root { --brand: #111111; --primary: var(--brand); }\n.dark { --other: #222222; }\n"
    data = _read_text(tmp_path, "nodark.css", css)

    assert data["roles"]["primary"] == {"light": "#111111", "dark": None, "token": "--primary"}
    assert _token(data, "--brand")["dark"] is None


def test_a_reference_into_a_component_rule_is_skipped(tmp_path: Path) -> None:
    css = ".button { --brand: #ffffff; }\n:root { --primary: var(--brand); }\n"
    data = _read_text(tmp_path, "scope.css", css)

    assert data["roles"] == {}
    assert data["tokens"] == []
    assert data["skipped"] == {"count": 1, "names": ["--primary"]}


def test_a_dark_reference_falls_back_to_the_light_value_of_its_target(tmp_path: Path) -> None:
    css = ":root { --base: #111111; --primary: #222222; }\n.dark { --primary: var(--base); }\n"
    data = _read_text(tmp_path, "fallback.css", css)

    assert data["roles"]["primary"] == {"light": "#222222", "dark": "#111111", "token": "--primary"}


def test_role_name_priority_and_important(tmp_path: Path) -> None:
    css = (
        ":root {\n  --color-primary: #333333;\n  --primary: #222222;\n"
        "  --role-primary: #111111 !important;\n  --color-accent: #444444;\n}\n"
    )
    data = _read_text(tmp_path, "priority.css", css)

    assert data["roles"]["primary"]["light"] == "#111111"
    assert data["roles"]["primary"]["token"] == "--role-primary"
    assert data["roles"]["accent"]["token"] == "--color-accent"
    assert _token(data, "--primary")["light"] == "#222222"


def test_a_long_prelude_makes_no_role(tmp_path: Path) -> None:
    selector = ":root, " + ", ".join(f".c{i}" for i in range(400))
    data = _read_text(tmp_path, "long.css", f"{selector} {{ --primary: #111111; }}\n")

    assert data["roles"] == {}
    assert data["tokens"] == []


@pytest.mark.parametrize(
    "css",
    [
        ":root { --a: 1; /* open",
        ':root { --a: "line\nbreak"; }',
        ':root { --a: "open',
        ":root { --a: " + "(" * 33 + ")" * 33 + "; }",
        "a {" * 33 + "}" * 33,
        ":root { --a: 1; }}",
        ":root { --a: 1;",
    ],
)
def test_css_that_cannot_be_parsed(tmp_path: Path, css: str) -> None:
    (tmp_path / "bad.css").write_text(css, encoding="utf-8")

    _expect_failure(_run("read", "bad.css", root=tmp_path), PARSE_LINE)


def test_css_nesting_at_the_limit_is_read(tmp_path: Path) -> None:
    css = "@layer a {" * 31 + " :root { --primary: #111111; } " + "}" * 31
    css += "\n:root { --b: calc" + "(" * 32 + "1" + ")" * 32 + "; }\n"

    assert _read_text(tmp_path, "deep.css", css)["roles"]["primary"]["light"] == "#111111"


def test_roles_come_only_from_root_theme_and_dark_rules(tmp_path: Path) -> None:
    css = ".btn { --primary: #ff0000; }\n:root { --primary: #0000ff; }\n"
    data = _read_text(tmp_path, "btn.css", css)

    assert data["roles"]["primary"] == {"light": "#0000ff", "dark": None, "token": "--primary"}
    assert data["tokens"] == []


COLOR_FORMS = {
    "--a": ("#abc", "#aabbcc"),
    "--b": ("#AABBCC", "#aabbcc"),
    "--c": ("rgb(255 0 0)", "#ff0000"),
    "--d": ("rgb(255, 128, 0)", "#ff8000"),
    "--e": ("rgb(100% 50% 0%)", "#ff8000"),
    "--f": ("rgba(0, 0, 255, 1)", "#0000ff"),
    "--g": ("rgb(0 0 255 / 100%)", "#0000ff"),
    "--h": ("hsl(0 100% 50%)", "#ff0000"),
    "--i": ("hsl(120deg, 100%, 25%)", "#008000"),
    "--j": ("oklch(1 0 0)", "#ffffff"),
    "--k": ("oklch(0 0 0)", "#000000"),
    "--l": ("oklch(0.62796 0.25768 29.2339)", "#ff0000"),
    "--m": ("oklch(62.796% 0.25768 29.2339deg)", "#ff0000"),
    "--n": ("oklch(0.9 0.4 145)", "#00ff00"),
    "--o": ("hsla(0 100% 50% / 1)", "#ff0000"),
    "--p": ("rgb(300 0 0)", "#ff0000"),
    "--q": ("hsl(-120 100% 50%)", "#0000ff"),
    "--r": ("oklch(1 0% 0)", "#ffffff"),
    "--u": ("oklch(1 0 0 / 1)", "#ffffff"),
    "--v": ("oklch(1e100 0 0)", "#ffffff"),
    "--w": ("hsl(120 150% 75%)", "#80ff80"),
}

SKIPPED_FORMS = {
    "--s1": "rgb(1e999 0 0)",
    "--s2": "rgb(0 0 255 / 0.5)",
    "--s3": "#ffffff80",
    "--s4": "#12345",
    "--s5": "red",
    "--s6": "oklch(0.7 none 30)",
    "--s7": "color(display-p3 1 0 0)",
    "--s8": "#abcd",
    "--s9": "rgb(1 2)",
    "--s10": "rgb(1 2 3 4)",
    "--s11": "oklch(1e200 0 0)",
    "--s12": "oklch(0.5 1e200 0)",
    "--s13": "oklch(5.5e102 0 0)",
}


def test_color_forms_convert_to_hex(tmp_path: Path) -> None:
    lines = [f"  {name}: {value};" for name, (value, _hex) in COLOR_FORMS.items()]
    lines += [f"  {name}: {value};" for name, value in SKIPPED_FORMS.items()]
    data = _read_text(tmp_path, "forms.css", ":root {\n" + "\n".join(lines) + "\n}\n")

    for name, (_value, expected) in COLOR_FORMS.items():
        assert _token(data, name)["light"] == expected, name
    assert set(data["skipped"]["names"]) == set(SKIPPED_FORMS)


def test_out_of_gamut_oklch_clamps_each_linear_channel() -> None:
    module = _load_script()

    assert module.parse_color("oklch(0.9 0.4 145)") == "#00ff00"
    assert module.parse_color("oklch(0.5 0.4 300)") == "#9300ff"


def test_tokens_stop_at_500_and_skipped_names_at_20(tmp_path: Path) -> None:
    body = "\n".join(f"  --t{i}: #000000;" for i in range(5000))
    body += "\n" + "\n".join(f"  --x{i}: a b c;" for i in range(25))
    data = _read_text(tmp_path, "many.css", ":root {\n" + body + "\n}\n")

    assert len(data["tokens"]) == 500
    assert data["truncated"] == 4500
    assert data["tokens"][0]["name"] == "--t0"
    assert data["skipped"] == {"count": 25, "names": [f"--x{i}" for i in range(20)]}


def test_imports_and_urls_are_never_opened(tmp_path: Path) -> None:
    css = (
        '@import "missing.css";\n'
        '@import url("also-missing.css");\n'
        ':root { --primary: #111111; --hero: url("missing.png"); }\n'
    )
    (tmp_path / "imports.css").write_text(css, encoding="utf-8")
    root = os.path.realpath(tmp_path)
    runner = (
        "import json, os, runpy, sys\n"
        "opened = []\n"
        "def hook(event, args):\n"
        "    if event == 'open' and isinstance(args[0], str):\n"
        "        opened.append(args[0])\n"
        "sys.addaudithook(hook)\n"
        f"sys.argv = [{str(SCRIPT)!r}, 'read', '--repo-root', {root!r}, 'imports.css']\n"
        "code = 0\n"
        "try:\n"
        f"    runpy.run_path({str(SCRIPT)!r}, run_name='__main__')\n"
        "except SystemExit as exc:\n"
        "    code = exc.code or 0\n"
        # A file opened relative to a directory descriptor shows a bare name.
        f"inside = [os.path.basename(p) for p in opened if not os.path.isabs(p)"
        f" or os.path.realpath(p).startswith({root!r} + os.sep)]\n"
        "sys.stderr.write(json.dumps({'code': code, 'opened': inside}))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", runner],
        capture_output=True,
        text=True,
        timeout=LIMIT_SECONDS,
        check=False,
    )
    report = json.loads(result.stderr)

    assert report["code"] == 0
    assert report["opened"] == ["imports.css"]
    assert json.loads(result.stdout)["roles"]["primary"]["light"] == "#111111"


# --- read: failures ---------------------------------------------------------


def _expect_failure(result: subprocess.CompletedProcess[str], line: str) -> None:
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == line + "\n"


@pytest.mark.parametrize(
    "rel",
    [
        "-x",
        "--help",
        "tokens/../theme.css",
        "theme.css\n",
        "my theme.css",
        "",
        "a" * 201,
    ],
)
def test_path_rule_refuses_unusual_names(tmp_path: Path, rel: str) -> None:
    (tmp_path / "theme.css").write_text(":root { --primary: #111111; }", encoding="utf-8")

    _expect_failure(_run("read", "--repo-root", str(tmp_path), rel, root=tmp_path), PATH_LINE)


def test_absolute_paths_through_a_linked_folder_are_read(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (real / "theme.css").write_text(":root { --primary: #111111; }", encoding="utf-8")
    (tmp_path / "link").symlink_to(real)

    for root in (real, tmp_path / "link"):
        result = _run("read", "--repo-root", str(root), str(tmp_path / "link" / "theme.css"), root=root)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["file"] == "theme.css"


def test_path_rule_refuses_the_root_and_a_root_that_is_a_file(tmp_path: Path) -> None:
    (tmp_path / "a.css").write_text(":root { --a: 1; }", encoding="utf-8")

    _expect_failure(_run("read", "--repo-root", str(tmp_path), ".", root=tmp_path), PATH_LINE)
    _expect_failure(_run("read", "--repo-root", str(tmp_path / "a.css"), "a.css", root=tmp_path), PATH_LINE)
    _expect_failure(_run("read", "a.css", "--repo-root", root=tmp_path), PATH_LINE)
    assert _run("read", "a.css", "--repo-root", str(tmp_path), root=tmp_path).returncode == 0


def test_format_is_checked_before_the_file_is_opened(tmp_path: Path) -> None:
    (tmp_path / "DESIGN_SYSTEM.md").write_text("# x\n", encoding="utf-8")
    (tmp_path / "a.css").write_text(":root { --a: 1; }", encoding="utf-8")

    _expect_failure(_run("read", "missing.txt", root=tmp_path), FORMAT_LINE)
    _expect_failure(_run("read", "DESIGN_SYSTEM.md", root=tmp_path), FORMAT_LINE)
    _expect_failure(_run("contrast", "a.css", root=tmp_path), FORMAT_LINE)


def test_links_inside_the_root_are_read_by_their_target_type(tmp_path: Path) -> None:
    (tmp_path / "real.css").write_text(":root { --primary: #111111; }", encoding="utf-8")
    (tmp_path / "link.css").symlink_to(tmp_path / "real.css")
    (tmp_path / "link.tokens.json").symlink_to(tmp_path / "real.css")

    assert _read(tmp_path, "link.css")["roles"]["primary"]["light"] == "#111111"
    _expect_failure(_run("read", "link.tokens.json", root=tmp_path), FORMAT_LINE)


def test_path_rule_refuses_files_outside_the_root(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (tmp_path / "outside.css").write_text(":root { --primary: #111111; }", encoding="utf-8")
    (root / "link.css").symlink_to(tmp_path / "outside.css")
    (root / "dir.css").mkdir()

    for rel in ("link.css", "dir.css", "missing.css", str(tmp_path / "outside.css")):
        _expect_failure(_run("read", "--repo-root", str(root), rel, root=root), PATH_LINE)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs on this platform")
def test_path_rule_refuses_a_fifo(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "pipe.css")

    _expect_failure(_run("read", "--repo-root", str(tmp_path), "pipe.css", root=tmp_path), PATH_LINE)


def test_failure_lines_by_cause(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("--primary: #111111;", encoding="utf-8")
    (tmp_path / "bad.tokens.json").write_text('{"role": {"primary": ', encoding="utf-8")
    (tmp_path / "latin1.css").write_bytes(b":root { --primary: #111111; } /* caf\xe9 */")
    (tmp_path / "big.css").write_text("a" * (HOSTILE_SIZE + 1), encoding="utf-8")
    (tmp_path / "list.tokens.json").write_text('["#111111"]', encoding="utf-8")

    def run(rel: str) -> subprocess.CompletedProcess[str]:
        return _run("read", "--repo-root", str(tmp_path), rel, root=tmp_path)

    _expect_failure(run("notes.txt"), FORMAT_LINE)
    _expect_failure(run("bad.tokens.json"), PARSE_LINE)
    _expect_failure(run("latin1.css"), ENCODING_LINE)
    _expect_failure(run("big.css"), SIZE_LINE)
    _expect_failure(run("list.tokens.json"), FORMAT_LINE)


def test_a_leading_byte_order_mark_is_ignored(tmp_path: Path) -> None:
    (tmp_path / "bom.css").write_bytes(b"\xef\xbb\xbf:root { --primary: #111111; }")

    assert _read(tmp_path, "bom.css")["roles"]["primary"]["light"] == "#111111"


def test_a_file_with_nothing_readable_still_reports_what_it_skipped(tmp_path: Path) -> None:
    data = _read_text(tmp_path, "empty.css", ":root { --shadow: 0 1px 2px red; }\n")

    assert data["roles"] == {}
    assert data["tokens"] == []
    assert data["skipped"] == {"count": 1, "names": ["--shadow"]}


def test_argument_errors_end_with_a_fixed_line(tmp_path: Path) -> None:
    _expect_failure(_run(root=tmp_path), PATH_LINE)
    _expect_failure(_run("write", "x.css", root=tmp_path), PATH_LINE)
    _expect_failure(_run("read", "a.css", "b.css", root=tmp_path), PATH_LINE)


def test_repo_root_defaults_to_the_environment(tmp_path: Path) -> None:
    (tmp_path / "theme.css").write_text(":root { --primary: #111111; }", encoding="utf-8")
    env = {**os.environ, "LP_REPO_ROOT": str(tmp_path)}
    result = _run("read", "theme.css", root=SCRIPT.parent, env=env)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["file"] == "theme.css"


def test_dtcg_value_forms(tmp_path: Path) -> None:
    big = 10**400
    dtcg = {
        "hexonly": {"$value": {"colorSpace": "display-p3", "components": [1, 0, 0], "hex": "#ff0000"}},
        "srgb": {"$value": {"colorSpace": "srgb", "components": [0, 0, 1]}},
        "group": {"$type": "dimension", "inner": {"gap": {"$value": "4px"}}},
        "count": {"$type": "number", "$value": "4"},
        "font": {"$type": "fontFamily", "$value": ["Fraunces", "serif"]},
        "half": {"$value": {"colorSpace": "srgb", "components": [0, 0, 1], "alpha": 0.5}},
        "flag": {"$value": {"colorSpace": "srgb", "components": [0, 0, 1], "alpha": True}},
        "range": {"$value": {"colorSpace": "srgb", "components": [0, 0, 2]}},
        "two": {"$value": {"colorSpace": "srgb", "components": [0, 0]}},
        "huge": {"$value": big},
        "hugecolor": {"$value": {"colorSpace": "srgb", "components": [big, 0, 0]}},
        "hugeoklch": {"$value": {"colorSpace": "oklch", "components": [1e200, 0, 0]}},
        "mismatch": {"$type": "dimension", "$value": "#ffffff"},
        "flagvalue": {"$value": True},
        "mixedfont": {"$type": "fontFamily", "$value": ["Fraunces", 5]},
    }
    data = _read_text(tmp_path, "forms.tokens.json", json.dumps(dtcg))

    assert _token(data, "hexonly")["light"] == "#ff0000"
    assert _token(data, "srgb")["light"] == "#0000ff"
    assert _token(data, "group.inner.gap") == {"name": "group.inner.gap", "type": "dimension", "light": "4px", "dark": None}
    assert _token(data, "count")["type"] == "number"
    assert _token(data, "font")["light"] == "Fraunces, serif"
    assert sorted(data["skipped"]["names"]) == sorted(
        ["half", "flag", "range", "two", "huge", "hugecolor", "hugeoklch", "mismatch", "flagvalue", "mixedfont"]
    )


def test_an_integer_too_long_for_python_is_one_unreadable_value(tmp_path: Path) -> None:
    text = '{"a": {"$value": 1' + "0" * 5000 + '}, "b": {"$value": "#111111"}}'
    data = _read_text(tmp_path, "long.tokens.json", text)

    assert _token(data, "b")["light"] == "#111111"
    assert data["skipped"] == {"count": 1, "names": ["a"]}


def test_dtcg_role_light_is_preferred_to_role(tmp_path: Path) -> None:
    dtcg = {
        "$type": "color",
        "base": {"$value": "#111111"},
        "role": {
            "primary": {"$value": "#999999"},
            "light": {"primary": {"$value": "{base}"}},
            "dark": {"primary": {"$value": "{base}"}},
        },
    }
    data = _read_text(tmp_path, "fallback.tokens.json", json.dumps(dtcg))

    assert data["roles"]["primary"] == {"light": "#111111", "dark": "#111111", "token": "role.light.primary"}
    assert _token(data, "role.primary")["light"] == "#999999"


def test_dtcg_duplicate_names_keep_the_first(tmp_path: Path) -> None:
    text = '{"a.b": {"$value": "#111111"}, "a": {"b": {"$value": "#222222"}}}'
    data = _read_text(tmp_path, "dup.tokens.json", text)

    assert [token["name"] for token in data["tokens"]] == ["a.b"]
    assert _token(data, "a.b")["light"] == "#111111"
    assert data["skipped"]["count"] == 1


def test_dtcg_nesting_deeper_than_32_cannot_be_parsed(tmp_path: Path) -> None:
    def nested(depth: int) -> str:
        return '{"g":' * depth + '{"$value": "#111111"}' + "}" * depth

    data = _read_text(tmp_path, "ok.tokens.json", nested(32))
    assert _token(data, ".".join(["g"] * 32))["light"] == "#111111"
    (tmp_path / "deep.tokens.json").write_text(nested(33), encoding="utf-8")
    _expect_failure(_run("read", "deep.tokens.json", root=tmp_path), PARSE_LINE)


# --- read: untrusted text ---------------------------------------------------


def test_names_and_values_with_unsafe_characters_never_reach_the_output(
    tmp_path: Path,
) -> None:
    dtcg = {
        "$type": "color",
        "ok": {"$value": "#111111"},
        "bad`tick": {"$value": "#222222"},
        "bad<tag": {"$value": "#333333"},
        "bad{brace": {"$value": "#444444"},
        "bad\nline": {"$value": "#555555"},
        "value": {
            "tick": {"$value": "#666666`"},
            "tag": {"$value": "<b>#777777</b>"},
            "brace": {"$value": "{#888888"},
        },
    }
    data = _read_text(tmp_path, "unsafe.tokens.json", json.dumps(dtcg))
    out = json.dumps(data)

    assert _token(data, "ok")["light"] == "#111111"
    for marker in ("`", "<", "bad", "\\n", "222222", "777777"):
        assert marker not in out, marker
    assert data["skipped"]["count"] == 7
    assert sorted(data["skipped"]["names"]) == ["value.brace", "value.tag", "value.tick"]

    css = ":root {\n  --ok: #111111;\n  --x: <b>;\n  --y: `#222222`;\n  --font-body: Inter<script>;\n}\n"
    data = _read_text(tmp_path, "unsafe.css", css)
    out = json.dumps(data)
    assert "<" not in out and "`" not in out
    assert sorted(data["skipped"]["names"]) == ["--font-body", "--x", "--y"]


# --- read: hostile inputs ---------------------------------------------------


def _pad(text: str, filler: str = " ") -> str:
    assert len(text) <= HOSTILE_SIZE
    return text + filler * (HOSTILE_SIZE - len(text))


def _repeat(unit: str) -> str:
    return _pad(unit * (HOSTILE_SIZE // len(unit)))


def _layer_names() -> str:
    names, size = [], len("@layer ;")
    while size + len(f"l{len(names)},") < HOSTILE_SIZE:
        names.append(f"l{len(names)}")
        size += len(names[-1]) + 1
    return _pad("@layer " + ",".join(names) + ";")


def _reference_chains() -> str:
    rules, size, index = [], len(":root{}"), 0
    while size + len(f"--c{index}:var(--c{index + 1});") < HOSTILE_SIZE:
        rules.append(f"--c{index}:var(--c{index + 1});")
        size += len(rules[-1])
        index += 1
    return _pad(":root{" + "".join(rules) + "}")


def _deep_layer_names() -> str:
    head, tail = "@layer a{" * 30, "}" * 30
    names, size = [], len(head) + len(tail) + len("@layer ;")
    while size + len(f"n{len(names)},") < HOSTILE_SIZE:
        names.append(f"n{len(names)}")
        size += len(names[-1]) + 1
    return _pad(head + "@layer " + ",".join(names) + ";" + tail)


def _digits(prefix: str, suffix: str) -> str:
    return prefix + "1" * (HOSTILE_SIZE - len(prefix) - len(suffix)) + suffix


HOSTILE_INPUTS = {
    "comments.css": ("/*" * (HOSTILE_SIZE // 2), PARSE_LINE),
    "string.css": (_pad(':root { --a: "', "a"), PARSE_LINE),
    "plain.css": ("a" * HOSTILE_SIZE, None),
    "braces.css": ("{" * HOSTILE_SIZE, PARSE_LINE),
    "decls.css": (_pad(":root {", "--a:")[:HOSTILE_SIZE], PARSE_LINE),
    "nested.tokens.json": (_pad("[" * 5000 + "]" * 5000), PARSE_LINE),
    "digits.css": (_digits(":root { --a: ", "!; }"), None),
    "digits.tokens.json": (_digits('{"a": {"$value": "', '!"}}'), None),
    "number.tokens.json": (_digits('{"a": {"$type": "number", "$value": "', '!"}}'), None),
    "layer-names.css": (_layer_names(), None),
    "anonymous-layers.css": (_repeat("@layer{}"), None),
    "not-chains.css": (_repeat(":root" + ":not(.a)" * 240 + "{--x:1}\n"), None),
    "selector-lists.css": (_repeat(":root" + ", .dark" * 330 + "{--x:1}\n"), None),
    "dotted-layer.css": (_pad("@layer " + ".".join(["a"] * ((HOSTILE_SIZE - 20) // 2)) + ";"), PARSE_LINE),
    "nested-dotted-layers.css": (
        _repeat(("@layer " + ".".join(["a"] * 990) + "{") * 2 + ":root{--a:1;}}}"),
        PARSE_LINE,
    ),
    "deep-layer-names.css": (_deep_layer_names(), None),
    "reference-chains.css": (_reference_chains(), None),
}


@pytest.mark.parametrize("name", sorted(HOSTILE_INPUTS))
def test_hostile_inputs_end_inside_the_limit(tmp_path: Path, name: str) -> None:
    text, line = HOSTILE_INPUTS[name]
    (tmp_path / name).write_text(text, encoding="utf-8")
    assert (tmp_path / name).stat().st_size == HOSTILE_SIZE

    result = _run("read", "--repo-root", str(tmp_path), name, root=tmp_path)

    if line is not None:
        _expect_failure(result, line)
    else:
        assert result.returncode == 0, result.stderr
        assert len(result.stdout) < 1000


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("[" * 65 + "]" * 65, PARSE_LINE),
        ("[" * 64 + "]" * 64, FORMAT_LINE),
        ('{"a": "' + "[{" * 70 + '"}', None),
        ('{"a": "\\"' + "[" * 70 + '"}', None),
    ],
)
def test_json_depth_is_checked_before_parsing(tmp_path: Path, text: str, line: str | None) -> None:
    (tmp_path / "deep.tokens.json").write_text(text, encoding="utf-8")

    result = _run("read", "--repo-root", str(tmp_path), "deep.tokens.json", root=tmp_path)

    if line is not None:
        _expect_failure(result, line)
    else:
        assert result.returncode == 0, result.stderr


def test_many_references_to_one_large_value_end_inside_the_limit(tmp_path: Path) -> None:
    css = ":root{--big: var(" + " " * 450_000 + "x);" + "".join(f"--a{i}: var(--big);" for i in range(25_000)) + "}"
    (tmp_path / "alias.css").write_text(css, encoding="utf-8")
    group = {f"f{i}": {"$value": "{big}"} for i in range(20_000)}
    dtcg = {"big": {"$type": "fontFamily", "$value": ["a"] * 90_000}, "g": {"$type": "fontFamily", **group}}
    (tmp_path / "font.tokens.json").write_text(json.dumps(dtcg, separators=(",", ":")), encoding="utf-8")

    css_data = _read(tmp_path, "alias.css")
    font_data = _read(tmp_path, "font.tokens.json")

    assert css_data["skipped"]["count"] == 25_001
    assert _token(font_data, "big")["light"] == "a, a, a, a"
    assert len(font_data["tokens"]) == 500


def test_long_var_chain_ends_inside_the_limit(tmp_path: Path) -> None:
    steps = 10_000
    body = "".join(f"--v{i}: var(--v{i + 1});\n" for i in range(steps)) + f"--v{steps}: #000000;\n"
    text = _pad(":root {\n" + body + "}\n/* ")[: HOSTILE_SIZE - 2] + "*/"
    (tmp_path / "chain.css").write_text(text, encoding="utf-8")
    assert (tmp_path / "chain.css").stat().st_size == HOSTILE_SIZE

    data = _read(tmp_path, "chain.css")

    assert data["truncated"] + len(data["tokens"]) + data["skipped"]["count"] == steps + 1
    assert _token(data, f"--v{steps - 16}")["light"] == "#000000"
    assert len(data["tokens"]) == 17
    assert data["skipped"] == {"count": steps - 16, "names": [f"--v{i}" for i in range(20)]}


# --- constants match the contract ------------------------------------------


def _contract_section(heading: str) -> str:
    text = CONTRACT.read_text(encoding="utf-8")
    start = text.find(f"\n## {heading}\n")
    assert start != -1, heading
    end = text.find("\n## ", start + 1)
    return text[start : end if end != -1 else len(text)]


def test_role_keys_and_pairs_match_the_contract() -> None:
    module = _load_script()
    roles_line = next(
        line for line in _contract_section("Roles").splitlines() if line.startswith("Eleven keys:")
    )
    pairs = [
        (match[0], match[1], float(match[2]))
        for match in re.findall(
            r"^\| `([a-z-]+)` +\| `([a-z-]+)` +\| ([0-9.]+) +\|$",
            _contract_section("Contrast pairs"),
            re.MULTILINE,
        )
    ]

    assert tuple(re.findall(r"`([a-z-]+)`", roles_line)) == module.ROLE_KEYS == ROLE_KEYS
    assert tuple(pairs) == module.CONTRAST_PAIRS
    assert module.CONTRACT_VERSION == 1


# --- contrast ---------------------------------------------------------------

CORE = ["Primary", "Secondary", "Accent", "Background", "Surface", "Text (primary)", "Text (secondary)"]
SEMANTIC = ["Success", "Warning", "Error", "Info"]
FILLED = {
    label: BRAND_ROLES["-".join(label.replace("(", "").replace(")", "").lower().split())]
    for label in CORE + SEMANTIC
}


def _design_system(values: dict[str, tuple[str, str]], dark: bool = False, extra: str = "") -> str:
    def table(labels: list[str]) -> str:
        if dark:
            rows = ["| Role | Value | Dark | Usage |", "| --- | --- | --- | --- |"]
            rows += [f"| {label} | {values[label][0]} | {values[label][1]} | note |" for label in labels]
        else:
            rows = ["| Role | Value | Usage |", "| --- | --- | --- |"]
            rows += [f"| {label} | {values[label][0]} | note |" for label in labels]
        return "\n".join(rows)

    return (
        "# Design System\n\n## Color Palette\n\n### Core Colors\n\n"
        + table(CORE)
        + "\n\n### Semantic Colors\n\n"
        + table(SEMANTIC)
        + "\n\n"
        + extra
        + "## Typography\n\n- **Heading font**: Fraunces\n"
    )


def _rows(output: str) -> list[list[str]]:
    rows = []
    for line in output.splitlines():
        if line.startswith("| ") and not line.startswith(("| Pair ", "| --- ")):
            rows.append([cell.strip() for cell in line.strip("|").split("|")])
    return rows


def _contrast_text(tmp_path: Path, text: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / "DESIGN_SYSTEM.md").write_text(text, encoding="utf-8")
    return _contrast(tmp_path, "DESIGN_SYSTEM.md")


@pytest.mark.parametrize(
    ("foreground", "ratio", "status"),
    [
        ("#000000", "21.00", "pass"),
        ("#777777", "4.48", "fail"),
        ("#767676", "4.54", "pass"),
        ("#158a00", "4.50", "fail"),
    ],
)
def test_contrast_ratio_and_status(tmp_path: Path, foreground: str, ratio: str, status: str) -> None:
    values = {label: ("TBD", "") for label in CORE + SEMANTIC}
    values["Background"] = ("#ffffff", "")
    values["Text (primary)"] = (foreground, "")
    result = _contrast_text(tmp_path, _design_system(values))

    assert result.returncode == 0, result.stderr
    assert _rows(result.stdout) == [
        ["text-primary on background", "light", foreground, "#ffffff", ratio, "4.5", status]
    ]


def test_contrast_output_is_the_finished_section(tmp_path: Path) -> None:
    values = {label: ("TBD", "") for label in CORE + SEMANTIC}
    values["Background"] = ("#ffffff", "")
    values["Text (primary)"] = ("#1f2937", "")
    values["Info"] = ("#1967d2", "")
    result = _contrast_text(tmp_path, _design_system(values))

    assert result.stdout == (
        "### Contrast\n"
        "\n"
        "| Pair | Theme | Foreground | Background | Ratio | Required | Status |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        "| text-primary on background | light | #1f2937 | #ffffff | 14.68 | 4.5 | pass |\n"
        "| info on background | light | #1967d2 | #ffffff | 5.37 | 3 | pass |\n"
        "\n"
        "Not computed: primary (placeholder), surface (placeholder), "
        "text-secondary (placeholder), success (placeholder), warning (placeholder), "
        "error (placeholder).\n"
        "\n"
        "The 3:1 rows cover large text and non-text use only. "
        "Text placed on a role's fill is not checked.\n"
    )


def test_contrast_on_the_template_tables(tmp_path: Path) -> None:
    light = _contrast_text(tmp_path, _design_system(FILLED))
    full = _contrast_text(tmp_path, _design_system(FILLED, dark=True))
    partial_values = dict(FILLED)
    partial_values["Surface"] = (FILLED["Surface"][0], "")
    partial_values["Info"] = (FILLED["Info"][0], " ")
    partial = _contrast_text(tmp_path, _design_system(partial_values, dark=True))

    assert len(_rows(light.stdout)) == 9
    assert "Not computed" not in light.stdout
    assert len(_rows(full.stdout)) == 18
    assert {row[1] for row in _rows(full.stdout)} == {"light", "dark"}
    assert "Not computed" not in full.stdout
    assert len(_rows(partial.stdout)) == 15
    assert "Not computed: surface (dark: no dark value), info (dark: no dark value).\n" in partial.stdout


def test_contrast_ignores_an_existing_section_and_reads_prose_cells(tmp_path: Path) -> None:
    values = dict(FILLED)
    values["Primary"] = ("Deep blue #1a73e8, our main brand color", "")
    old = (
        "### Contrast\n\n| Pair | Theme | Foreground | Background | Ratio | Required | Status |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        "| text-primary on background | light | #000000 | #000000 | 1.00 | 4.5 | fail |\n\n"
    )
    with_old = _contrast_text(tmp_path, _design_system(values, extra=old))
    without = _contrast_text(tmp_path, _design_system(values))

    assert with_old.stdout == without.stdout
    assert ["primary on background", "light", "#1a73e8", "#ffffff", "4.51", "3", "pass"] in _rows(
        without.stdout
    )


def test_contrast_reasons_for_rows_not_computed(tmp_path: Path) -> None:
    values = dict(FILLED)
    values["Warning"] = ("TBD", "")
    values["Error"] = ("[hex]", "")
    values["Success"] = ("a calm green", "")
    result = _contrast_text(tmp_path, _design_system(values))

    assert (
        "Not computed: success (unreadable), warning (placeholder), error (placeholder).\n"
        in result.stdout
    )
    assert "calm" not in result.stdout


def test_contrast_table_edges(tmp_path: Path) -> None:
    core = "\n".join(f"| note | {label} | {FILLED[label][0]} |" for label in CORE)
    late = "x" * 210 + " #000000"
    text = (
        "### Core Colors\n\n| Usage | Role | Value |\n| --- | --- | --- |\n"
        "| note | Accent |\n"
        f"{core}\n"
        "| note | Primary | #000000 |\n"
        "\n### Semantic Colors\n\n| Role | Value | Dark |\n| --- | --- | --- |\n"
        f"| Success | {late} | not a color |\n"
        "| Info | #1967d2 |" + " x |" * 14 + "\n"
        "## Next\n\n| Warning | #000000 |\n"
    )
    result = _contrast_text(tmp_path, text)
    rows = _rows(result.stdout)

    assert result.returncode == 0, result.stderr
    assert ["primary on background", "light", "#1a73e8", "#ffffff", "4.51", "3", "pass"] in rows
    assert ["info on background", "light", "#1967d2", "#ffffff", "5.37", "3", "pass"] in rows
    assert "success (unreadable), success (dark: unreadable), warning (unreadable)" in result.stdout


def test_contrast_reads_twelve_columns_and_skips_unconvertible_cells(tmp_path: Path) -> None:
    # Dark is the 13th column, so only the twelve-column limit keeps it out.
    filler = " | ".join(f"c{i}" for i in range(10))
    cells = " | ".join("x" for _ in range(10))
    text = _design_system(FILLED).replace(
        "| Role | Value | Usage |\n| --- | --- | --- |",
        f"| Role | Value | {filler} | Dark\n| --- | --- |" + " --- |" * 11,
        1,
    )
    text = text.replace("| Primary | #1a73e8 | note |", "| Primary | oklch(5.5e102 0 0) | note |")
    text = text.replace("| Background | #ffffff | note |", f"| Background | #ffffff | {cells} | #000000")
    result = _contrast_text(tmp_path, text)

    assert result.returncode == 0, result.stderr
    assert "dark" not in result.stdout
    assert "primary (unreadable)" in result.stdout


def test_contrast_with_no_color_table(tmp_path: Path) -> None:
    _expect_failure(_contrast_text(tmp_path, "# Design System\n\nNothing here.\n"), FORMAT_LINE)


def test_contrast_hostile_tables_end_inside_the_limit(tmp_path: Path) -> None:
    (tmp_path / "pipes.md").write_text("|" * HOSTILE_SIZE, encoding="utf-8")
    pipes = _contrast(tmp_path, "pipes.md")
    values = dict(FILLED)
    values["Primary"] = ("x" * 900_000, "")
    big = _contrast_text(tmp_path, _design_system(values))

    assert pipes.returncode == 2
    assert big.returncode == 0
    assert "primary (unreadable)" in big.stdout
