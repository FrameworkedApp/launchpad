---
name: lp-define
description: Detect the project's stack and scaffold the 4 canonical architecture docs + section registry + .launchpad/config.yml, adapted to what was detected. Honors an interactive overwrite menu and applies secret-scan + manifest-strip guardrails. The biggest lift in the harness pipeline.
---

# /lp-define

The definition phase. Detects your project's stack, scaffolds the canonical
architecture docs adapted to what's actually there, and seeds
`.launchpad/config.yml` so every downstream command has the state it needs.

This command replaces the old thin meta-orchestrator. It now does the work
directly — powered by the plugin's shared infrastructure (stack detector,
stack adapters, Jinja2 generator, secret scanner).

---

## Step 0: Prerequisite & Capability Check

Before generating anything, confirm what we're looking at and what's already
on disk.

### 0.1 — Detect the stack (single confirmation up front)

Run `${CLAUDE_PLUGIN_ROOT}/scripts/plugin-stack-detector.py`. Summarize the result for the user
in ONE message (not seven per-doc prompts — prompt fatigue is a real failure
mode):

> "Detected stack: **TypeScript monorepo** (Next.js 15, Hono, Prisma, Turborepo)
> plus **Python** (Django).
>
> I'll scaffold 4 architecture docs, a section registry, and `.launchpad/config.yml`
> adapted to this stack. Overwrite behavior for any existing files: interactive
> per-file prompt with diff preview. Proceed? [Y/n]"

If the user declines, exit cleanly.

If the detector returned `zero_manifest: true`:

> "I didn't find any recognized manifests. I can scaffold a generic skeleton
> you fill in manually, or you can name your stack and I'll use closer
> defaults. What would you like?"

### 0.2 — Check for pre-existing canonical files

The generator handles the overwrite policy itself. Do NOT inline the skip/prompt
logic here — that's exactly the kind of drift the shared-helper rule
forbids.

---

## Step 1: Run the generator

Invoke `${CLAUDE_PLUGIN_ROOT}/scripts/lp_define_runner.py`:

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/lp_define_runner.py \
  --repo-root=$PWD \
  --product-name="<user-provided name, or existing PRD H1 if re-running>"
```

The runner emits the trust-model banner BEFORE the gate fires:

> "This command will render and atomically write the LaunchPad infrastructure
> overlay. All rendered content is scanned against `.launchpad/secret-patterns.txt`
> before any disk write; if any secret pattern matches, all writes are refused."

The runner does:

1. **Detect** — runs the stack detector (manifest allowlist, 1MB cap, bounded walk)
2. **Compose** — single-stack adapter OR polyglot composer (multi-language path);
   applies `polyglot_path_rewriter._rewrite_adapter_paths` against
   `.launchpad/scaffold-receipt.json` so receipt-driven paths flow into the
   rendered docs
3. **Render** — 5 canonical docs + section registry + config.yml + agents.yml
   through Jinja2 with `select_autoescape(enabled_extensions=('html','htm','xml'),
default=False)`. Markdown and YAML render variable content verbatim;
   variable values are strings, never re-parsed as Jinja syntax, so the SSTI
   guard is the template model itself rather than HTML autoescape (which would
   only corrupt benign text like `R&D <Pilot>`). YAML safety relies on `tojson`
   / explicit yaml-safe quoting in template bodies. `StrictUndefined` makes
   missing variables fail loudly
4. **Buffered batch + scan** — `RendererBase.render_batch` accumulates
   the full output in memory; `scan_batch` runs `.launchpad/secret-patterns.txt`
   (with `BUNDLED_DEFAULT_PATTERNS` as the fresh-greenfield fallback) over every
   rendered file. Any match aborts the run BEFORE any disk write — the
   atomic-batch-or-none invariant per Phase 8.5 plan section 3.11 (DA1' = a2)
5. **Apply overwrite menu** per existing file:
   `[k]eep / [o]verwrite / [d]iff preview / [a]ll-overwrite / [s]kip-all`
   - `.launchpad/config.yml` and `.launchpad/agents.yml` are **never**
     included in `[a]ll-overwrite` — always individual prompt with mandatory
     diff (user-tuned state is too costly to lose)
6. **Write** — atomic-all-or-none via `RendererBase.write_batch` on the
   accepted subset; the gate re-scans (cache-fast) before any write lands

The runner is non-interactive-safe: if stdin isn't a TTY and `--force`
isn't passed, it defaults every existing-file prompt to `keep`. This makes
re-runs in CI safe by default.

### Stack persistence (v2.1 Phase 6 §3.6)

`/lp-define` writes the resolved stack id(s) to `.launchpad/config.yml`
at the **top level** as `stacks: [<id>]` (matches Phase 4
`auto_promote_stack_to_stacks()` write location). Atomic writes route
through `lp_bootstrap.policy.write_config_yaml_atomic` (Phase 8.5
`atomic_write_replace` lint allowlist surface). On re-run, the persisted
stacks are read via `read_stacks()` in `plugin-config-loader.py`, which layers
over `auto_promote_stack_to_stacks()` and discards the returned warnings
list (caller-side tuple-discard; no helper modification).

To re-detect the stack id after refactoring (e.g., adding Rails to a
project that previously detected as generic Ruby):

```bash
# Bare flag: aborts with exit 65 (EX_DATAERR) if detected id differs
# from persisted; safe sanity check.
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/lp_define_runner.py \
  --repo-root=$PWD --redetect-stack

# --force is the confirmation token (no Y/N prompt; safe in CI). Detector
# runs ONCE; persisted stacks: line is overwritten via atomic write.
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/lp_define_runner.py \
  --repo-root=$PWD --redetect-stack --force
```

Pipeline / commands / paths sections of `config.yml` are preserved
(only the `stacks:` line is rewritten).

If `--redetect-stack` adds or changes a Python-bearing stack
(e.g. adds `nextjs_fastapi` to a previously-detected `nextjs_standalone`
project), also re-run `/lp-bootstrap` so `lefthook.yml` re-renders with
the propagated Python gates. Auto-rerender on `--redetect-stack` is
queued for v2.2.

## Python gates installed (consumer install required BEFORE first commit)

When `nextjs_fastapi` (or any future Python-bearing stack) is in the
detected stacks, the rendered `lefthook.yml` ships 5 Python gates
(bandit, ruff-check, ruff-format-check, pyright, pytest). They will fail
your first commit unless the tools are installed:

```
pip install 'bandit>=1.7.10' 'ruff>=0.5' 'pyright>=1.1.350' 'pytest>=8'
```

Recommended `pyproject.toml` addition (avoids bandit noise on test code):

```
[tool.bandit]
exclude_dirs = ["tests"]
```

Tooling notes:

- Prefer a virtual environment (`venv` / `poetry` / `uv`) over system pip.
- For a one-off skip without editing `lefthook.yml`: `LEFTHOOK=0 git commit ...`.
- To opt out permanently: remove the gate entry from `lefthook.yml`.

See https://github.com/FrameworkedApp/launchpad/blob/main/docs/architecture/CI_CD.md#consumer-python-gates

---

## Step 1.5: Brownfield infrastructure auto-invoke (v2.1 Phase 3 §3.9)

**Brownfield only.** After the generator returns, classify the
infrastructure overlay state via `cwd_state.infrastructure_present(cwd)`.
The 5-state enum dispatches as follows:

| State               | Action                                                            |
| ------------------- | ----------------------------------------------------------------- |
| `FULL`              | skip `/lp-bootstrap`                                              |
| `PARTIAL_MISSING`   | auto-invoke `/lp-bootstrap` to fill (with consent prompt)         |
| `PARTIAL_STALE`     | auto-invoke `/lp-bootstrap --refresh-all` (with consent prompt)   |
| `PRESENT_UNMANAGED` | adopt: write manifest from current disk shas without re-rendering |
| `ABSENT`            | auto-invoke `/lp-bootstrap` (with consent prompt)                 |

Before any write fires, surface the consent prompt:

```
LaunchPad will create N files in your project, including E executable
scripts (marked * in the list). Files: [list].
Proceed? [Y/n]
```

Count N and E from the files this run will create, never from a fixed
number: E is the number of those files whose row in `INFRASTRUCTURE_FILES`
(`scripts/lp_bootstrap/__init__.py`) has an executable mode, such as the
compound loop scripts and the git hook helpers that lefthook runs on commit.

Default Y. CI / scripted contexts must pass `--accept-bootstrap` so the
non-interactive flow honors the consent gate without a TTY (per harden
A11). Refusing the prompt leaves the project in its current state and
records an INFO log; `/lp-define` may be re-run to retry the consent.

The bootstrap call is in-process: `lp_bootstrap.engine.run_bootstrap(cwd,
mode="brownfield-auto", refresh_paths=...)`. Failure surfaces a
structured `BootstrapResult` with `outcome != "success"`; the prompt
echoes the remediation field of the first error so the user knows the
next step.

---

## Step 2: Verify + Transition

Check the generator's JSON summary (`written` / `kept` / `skipped` lists).
When `.launchpad/config.yml` is in `written`, show `seeded_commands` as editable defaults under `commands.*` in that file; when it was kept, say the existing commands were left as they are.
If everything looks right:

> "Scaffolded the canonical docs adapted to your stack. Review
> `docs/architecture/` and fill in the placeholder sections.
>
> When ready, run `/lp-shape-section <name>` to add the first implementation
> section, then `/lp-plan <name>` to start planning."

If the generator reported secret-scan findings:

> "I found something that looks like a secret in the rendered output. I've
> refused to write. Review the flagged lines, redact the values, and re-run.
> If it's a false positive, add a narrower exception to
> `.launchpad/secret-patterns.txt`."

---

## Step 3: Render the Tier 1 governance reveal panel

Per OPERATIONS §5, after the generator's JSON summary, render the Tier 1
reveal panel so the user sees concrete proof of what governance gates were
installed. The panel variant depends on the cwd state captured by Step 0.1
(greenfield vs. brownfield).

### Greenfield variant

If `cwd_state == "empty"` AND `.launchpad/scaffold-receipt.json` exists,
read the receipt's `tier1_governance_summary` block and render:

```
✓ Tier 1 governance kernel installed:

  • REPOSITORY_STRUCTURE.md whitelists <whitelisted_paths> paths; CI rejects anything else
    → blocks structure-drift PRs before reviewer time is wasted
  • lefthook pre-commit hooks gate: <lefthook_hooks joined with ", ">
    → catches `.env.local` leaks and broken types before push
  • .launchpad/config.yml drives <slash_commands_wired> slash commands across
    your project lifecycle
    → consistent /lp-build, /lp-define, /lp-commit semantics across sessions
  • .harness/ captures run logs, observations, todos for compound
    learning
    → past mistakes inform future review agents automatically
  • docs/architecture/ — <architecture_docs_rendered> living architecture docs, kept current
    by /lp-define re-runs
    → architecture stays in sync with code; no doc rot

Telemetry: local-only (.harness/observations/v2-pipeline-*.jsonl).
Opt out via .launchpad/config.yml: telemetry: off.
CI users: set CI=true + LP_CONFIG_AUTO_REVIEW=1 (with positive CI
filesystem signal) to skip config-review prompts on first invocation.

Run /help to see what slash commands are now available, or
/lp-build when you're ready to ship a feature.
```

Compute the bracketed values:

- `<lefthook_hooks>` and `<architecture_docs_rendered>` come from the
  receipt's `tier1_governance_summary` (these are known at scaffold-stack
  time and sealed into the receipt's sha256).
- `<whitelisted_paths>` is **computed live** at panel-render time by
  reading the just-rendered `docs/architecture/REPOSITORY_STRUCTURE.md` and
  counting entries under its `whitelist:` (or equivalent) section. The
  receipt carries `null` for this field by design — `/lp-scaffold-stack`
  doesn't render REPOSITORY_STRUCTURE.md, `/lp-define` does (PR #41 cycle
  8 #1 closure).
- `<slash_commands_wired>` is **computed live** by counting the number of
  slash commands referenced in `.launchpad/config.yml` (sum of unique
  command names across all `commands.*` arrays). The receipt also carries
  `null` for this field.

If the receipt's `whitelisted_paths` or `slash_commands_wired` is `null`
(expected for v2.0 receipts), fall back to live filesystem counts. If the
receipt is missing OR malformed, fall back to the brownfield variant
rather than inventing numbers.

### Brownfield variant

If `cwd_state != "empty"` OR no scaffold-receipt is available, render each
line from what exists on disk after this run (no chain-of-custody, no
receipt SHA cross-check). Never print "verified", "installed" or "all gates
green" for a gate whose files are absent, including when the user declined
the infrastructure prompt:

```
Tier 1 governance after this run:

  • REPOSITORY_STRUCTURE.md: <N> paths whitelisted (<M> new this run);
    enforced: <yes, by scripts/maintenance/check-repo-structure.sh | no, the
    structure check is not installed>
  • lefthook pre-commit hooks: <configured in lefthook.yml and active in
    <hooks folder> | configured, not active until `lefthook install` runs |
    not installed>
  • .launchpad/config.yml: <N> slash commands wired; <K> of test,
    typecheck, lint and build set (empty lists are skipped)
  • .harness/: <N> observations, <M> todos | not created
  • docs/architecture/: <N> architecture docs written or refreshed this run

Telemetry: local-only (.harness/observations/v2-pipeline-*.jsonl).
Opt out via .launchpad/config.yml: telemetry: off.
```

`<hooks folder>` is the path `git rev-parse --git-path hooks` prints, which
follows `core.hooksPath` and linked worktrees; never assume `.git/hooks`. The
hooks are active only when that folder's `pre-commit` hook is executable and
runs lefthook; a hook that is not executable, or one another tool installed,
reads "configured, not active until `lefthook install` runs". Decide it with:

```bash
HOOKS_DIR=$(git rev-parse --git-path hooks)
if [ -x "$HOOKS_DIR/pre-commit" ] && grep -q lefthook "$HOOKS_DIR/pre-commit"; then
  HOOKS_ACTIVE=yes
else
  HOOKS_ACTIVE=no
fi
```

When any gate reads "not installed" or "not created", add one line naming
how to add it: run `/lp-define` again and accept the infrastructure prompt,
or run `/lp-bootstrap`. Close with the next step, `/lp-shape-section
<name>`, and suggest `/lp-build` only when `HOOKS_ACTIVE=yes`.

### Telemetry-disabled modifier

If `.launchpad/config.yml` has `telemetry: off`, replace the two telemetry
lines (Telemetry / Opt-out) in either variant with the single line:

```
Telemetry: disabled (.launchpad/config.yml: telemetry: off).
```

---

## Acceptance behavior

- **Greenfield (empty repo)**: LaunchPad defaults; 4-doc scaffold + config.yml.
- **Brownfield TS monorepo**: detects actual stack; docs reflect reality.
- **Brownfield Django**: detects Python; `pipeline.design = skipped`; APP_FLOW.md
  explicitly notes backend-only shape.
- **Polyglot (TS + Python)**: `commands.test` is `["pnpm test", "pytest"]`;
  TECH_STACK mentions both languages.
- **Re-run on configured repo**: `keep` is the default; no user-authored
  content is silently clobbered.
- **Zero-manifest**: falls through to the `generic` adapter; prompts user
  for language/framework rather than guessing.
- **`--force` mode**: still can't overwrite `.launchpad/config.yml` or
  `.launchpad/agents.yml` without an individual confirm.

---

## Subcommands (legacy — kept for users who want fine control)

- `/lp-define-product` — refine just the PRD (if you want to iterate on it
  separately from the generator's scaffold)
- `/lp-define-design` — refine the design system (v1.1 scope)
- `/lp-define-architecture` — refine BACKEND_STRUCTURE
- `/lp-shape-section` — append a section spec to `docs/tasks/SECTION_REGISTRY.md`

These still exist as commands; `/lp-define` no longer orchestrates them by
default. Invoke them directly when you want targeted refinement after the
initial scaffold.
