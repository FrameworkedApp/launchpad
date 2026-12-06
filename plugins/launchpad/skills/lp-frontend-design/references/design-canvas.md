# Design canvas

> **Loaded when:** `/lp-design-canvas` writes to or reads from a canvas, and when `plugin-canvas-check.py` or `lp-canvas-design-sync` needs the shared names.

## Frames

Paper artboards: `LaunchPad design system specimen` (960 px wide), `<section> / desktop` (1280 px wide) and `<section> / mobile` (375 px), height `fit-content`. Claude Design artboard files: `Main.dc.html` (the specimen, always the canvas's first file), `<section>-desktop.dc.html` and `<section>-mobile.dc.html`, each listed in `canvas.json`. Frames are found by name, never by position. `<section>` is lowercase kebab case, `[a-z0-9-]{1,60}`, other than `refresh` and `choose`.

## Ids

Every element LaunchPad writes carries an id: `layer-name="lp-<id>"` in Paper, `data-lp-id="<id>"` in Claude Design. Section ids are `e1` to `eN`; a frame whose ids are all of that form is read as a section, any other set as the specimen. On the specimen, an element without an id is a sample: drawn, never read back. Each specimen id is read from one property and maps to one DESIGN_SYSTEM.md field:

| Id                                                                 | Property           | Paper token                           | DESIGN_SYSTEM.md field, as the script prints it                                    |
| ------------------------------------------------------------------ | ------------------ | ------------------------------------- | ---------------------------------------------------------------------------------- |
| `color-<role>`, role from `ROLE_KEYS` of `plugin-design-tokens.py` | `background-color` | `--color-lp-<role>`                   | `Core Colors: <Role>, Value` (`Semantic Colors` for success, warning, error, info) |
| `font-heading`, `font-body`, `font-mono`                           | `font-family`      | `--font-lp-heading`, `-body`, `-mono` | `Typography: Heading font`, `Body font`, `Monospace font`                          |
| `size-base`                                                        | `font-size`        | `--text-lp-base`                      | `Typography: Base size`                                                            |
| `space-<px>`                                                       | `width`            | `--spacing-lp-<px>`                   | `Spacing & Layout: Scale entry <px>` (that entry of the Scale line)                |
| `radius` (only when DESIGN_SYSTEM.md has a Radius line)            | `border-radius`    | `--radius-lp`                         | `Spacing & Layout: Radius`                                                         |

A specimen layer binds its property to its token (`var(--color-lp-accent)`). A changed token and a changed layer with the same id are one item; the layer's own value wins when it no longer references the token. A font prints as the family name only.

## Serializing snippet

Run in the browser at one viewport width with the section's root selector and `layer-name` (Paper) or `data-lp-id` (Claude Design). Ids are the same at both widths when the page renders the same markup at both; `markup` is a hash of every element's tag, class, parent id and own text in document order, and the command stops when the two widths' fingerprints differ. Text is escaped. The HTML copies no other attribute and no form value; the element records keep the class string so the sync agent can find each element. It returns `{error}` for an unknown id attribute, a root that is missing, invalid, hidden, `display: contents` or inside an SVG or a skipped element, or more than 80 visible elements (an SVG's inner shapes are not counted).

<!-- prettier-ignore -->
```js
(rootSelector, idAttr) => {
  const TAGS = new Set(["div", "section", "header", "footer", "nav", "main", "aside", "article", "ul", "ol", "li", "p", "span", "h1", "h2", "h3", "h4", "h5", "h6", "button", "a", "hr"]);
  const PROPS = ["display", "flex-direction", "flex-wrap", "flex-grow", "flex-shrink", "flex-basis", "row-gap", "column-gap", "align-items", "align-self", "align-content", "justify-content", "text-align", "box-sizing", "width", "max-width", "margin-top", "margin-right", "margin-bottom", "margin-left", "padding-top", "padding-right", "padding-bottom", "padding-left", "border-width", "border-style", "border-color", "border-radius", "background-color", "color", "font-family", "font-size", "font-weight", "line-height"];
  const INITIAL = { "flex-direction": "row", "flex-wrap": "nowrap", "flex-grow": "0", "flex-shrink": "1", "flex-basis": "auto", "row-gap": "normal", "column-gap": "normal", "align-items": "normal", "align-self": "auto", "align-content": "normal", "justify-content": "normal", "text-align": "start", "max-width": "none", "border-width": "0px", "border-style": "none", "border-radius": "0px", "background-color": "rgba(0, 0, 0, 0)" };
  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const FORM = new Set(["textarea", "select", "option", "input"]);
  if (idAttr !== "layer-name" && idAttr !== "data-lp-id") return { error: "unknown id attribute" };
  let root;
  try { root = document.querySelector(rootSelector); } catch { return { error: "invalid root selector" }; }
  if (!root) return { error: "root not found" };
  const all = [root, ...root.querySelectorAll("*")].filter((el) => !el.closest("script, style, noscript, template, iframe") && !el.parentElement?.closest("svg"));
  const ids = new Map(all.map((el, i) => [el, "e" + (i + 1)]));
  let markup = all.length;
  const own = (el) => [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join("").trim();
  for (const el of all) for (const c of `${el.tagName} ${el.getAttribute("class") || ""} ${ids.get(el.parentElement) || ""} ${own(el)}|`) markup = (markup * 31 + c.charCodeAt(0)) | 0;
  if (!ids.has(root)) return { error: "the root is inside an svg or a skipped element" };
  const seen = new Map();
  const visible = (el) => {
    if (!seen.has(el)) {
      const cs = getComputedStyle(el), r = el.getBoundingClientRect();
      seen.set(el, cs.display !== "none" && cs.visibility !== "hidden" && (cs.display === "contents" || r.width > 1 || r.height > 1));
    }
    return seen.get(el);
  };
  if (!visible(root) || getComputedStyle(root).display === "contents") return { error: "the root is not a visible element with its own box" };
  if (all.filter(visible).length > 80) return { error: "more than 80 visible elements: choose a narrower root" };
  const rootBox = root.getBoundingClientRect();
  const elements = [], flattened = [];
  const build = (el) => {
    if (!ids.has(el) || !visible(el)) return "";
    const cs = getComputedStyle(el), id = ids.get(el), name = el.tagName.toLowerCase(), box = el.getBoundingClientRect();
    if (cs.display === "contents") return [...el.children].map(build).join("");
    const text = FORM.has(name) ? "" : [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(" ").replace(/[ \t\n\r\f]+/g, " ").replace(/^ | $/g, "");
    const media = name === "img" || name === "svg";
    const tag = !media && TAGS.has(name) ? name : "div";
    const style = PROPS.map((p) => [p, cs.getPropertyValue(p)])
      .filter(([p, v]) => v !== INITIAL[p] && !(/^(margin|padding)-/.test(p) && v === "0px") && !(p === "border-color" && cs.borderStyle === "none"))
      .map(([p, v]) => `${p}: ${v}`);
    if (media) style.push(`height: ${box.height}px`);
    if (/^(grid|inline|table)/.test(cs.display)) flattened.push(id);
    elements.push({ id, tag: name, class: el.getAttribute("class") || "", text, box: [box.x - rootBox.x, box.y - rootBox.y, box.width, box.height].map(Math.round) });
    const inner = media || FORM.has(name) ? "" : esc(text) + [...el.children].map(build).join("");
    const attr = idAttr === "layer-name" ? `lp-${id}` : id;
    return `<${tag} ${idAttr}="${attr}" style="${esc(style.join("; "))}">${inner}</${tag}>`;
  };
  return { html: build(root), elements, flattened, markup };
};
```

`flattened` lists ids whose layout is grid, inline or table, which Paper's `write_html` does not support. Hidden elements (`display: none`, `visibility: hidden`, or at most 1 px in both directions) are left out; a `display: contents` wrapper is not written and has no record (its own text is dropped); its number is skipped, so the other ids stay the same. An element's own text is written before its child elements, so text mixed with inline elements is regrouped. Shadow DOM content is not read. Boxes are relative to the root.

## Read-back

An artboard file that contains `<![` or `<?`, holds a comment without its end, or does not end with a tag is not read: the standard HTML parser slows to minutes on such input. `plugin-canvas-check.py diff` takes the Paper frame's `get_jsx` text with `--map` (the `{node id: layer name}` pairs of the `write_html` result) and `--tokens` (two `get_tokens` lists), or the Claude Design artboard file. Items carry `kind` (`token`, `style`, `text`, `moved`, `added`, `removed`), `id`, and as the kind needs `property`, `was`, `now`, `field` (specimen), `token` with `binding` (`attached` or `detached`), `parent`, `after`, `tag` and `text`. Added elements get ids `added-1`, `added-2` and so on. An earlier value that would not pass the checks today prints as `(not shown: not accepted)`. Entries under `ignored` carry `id`, `reason` and sometimes `property`; a moved element's own width, height and flex changes are ignored as `follows the move`; past 200 entries one last entry, `more`, gives the count not listed. A tracked element whose tag changed is ignored as `its element type changed on the canvas`, an element added outside the section's root as `an element added outside the section`, a section element with an id the baseline did not have as `an element with an id the frame did not have`, an edit to a specimen sample as `an edit to a sample`, a specimen reorder as `moved on the canvas`, and a specimen token whose id has no layer on the frame as `no layer for this token on the specimen`: these are listed, so a refresh asks before replacing the frame. A new element around existing elements is not an `added` item: the whole edit is ignored as `a new element around existing elements`. A spacing item's `field` names the Scale entry the swatch held in the baseline, which after an applied change is no longer the number in its id.

The command saves the section items the user accepts in `<section>.items.json`, each with `frame` (`desktop` or `mobile`), for `lp-canvas-design-sync`. `token` items and every specimen item are applied by the command itself.

## State and export

State, in `.harness/design-artifacts/canvas/` (git-ignored, one machine): `<frame>.source.txt` (the baseline: Paper's JSX text block without the file header, or the artboard file), `<frame>.current.txt` (the read-back), `<frame>.map.json` (Paper), `<section>.elements.json` (the snippet's records), `<section>.items.json` (the accepted items), `specimen.tokens.json` and `specimen.tokens.current.json` (Paper), and `local.json` (`canvas`, `canvas_id`: the Paper file id or the Claude Design artifact address, and `frames`: each frame's name with its frame id; a baseline counts only when these match). `<frame>` is `specimen`, `<section>-desktop` or `<section>-mobile`.

Export, in `.harness/design-artifacts/` after a section sync, read by build-time review by these fixed names: `<section>-canvas-desktop` and `-mobile` (`.jsx` for Paper, `.html` for Claude Design: the baselines after the sync), `<section>-canvas.png` (Paper only) and `<section>-canvas.json`: `{"schema": 1, "section": "...", "canvas": "...", "synced_at": "...", "not_applied": [{"id": "...", "property": "...", "reason": "declined" | "unplaced"}]}`, where `synced_at` is the UTC time of the sync in ISO 8601, from `date -u +%Y-%m-%dT%H:%M:%SZ`. No file id, link or account name is in them.
