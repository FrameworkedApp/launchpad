# Methodology

AI coding tools are powerful. Without structure, they're a trap.

You prompt an agent to build a feature. It generates code that looks right, until you discover it hallucinated an API, ignored your existing patterns, or duplicated a utility that already exists. You fix it, start a new session, and the agent has forgotten everything. No specs. No guardrails. No memory. Just vibes.

The best practices exist. Spec-driven development. Compound loops with fresh context. Structure enforcement. Automated quality gates. Context engineering via CLAUDE.md. They're scattered across blog posts, repos, and conference talks. You know you should set them up. You haven't had time.

LaunchPad is an AI coding harness where all of it is already wired in and working. Install the plugin into any repository, run `/lp-kickoff`, and start building with an AI workflow that has specs, guardrails, autonomous execution loops, pre-commit hooks, CI pipelines, and automated code review, from the first commit.

For the day-to-day workflow guide, see [How It Works](HOW_IT_WORKS.md).

---

**Contents:**

- [The six-layer model](#the-six-layer-model)
- [The four meta-orchestrators](#the-four-meta-orchestrators)
- [Design principles](#design-principles)
- [The agent fleet](#the-agent-fleet)
- [Skill creation infrastructure](#skill-creation-infrastructure)
- [Inspirations and credits](#inspirations-and-credits)

---

## The six-layer model

LaunchPad organizes AI-assisted development into six layers. Each layer addresses a specific failure mode of unstructured AI coding. They build on each other sequentially: scaffold provides runtime infrastructure, definition produces specs, planning converts specs into hardened plans, execution builds and ships, quality catches mistakes through multi-agent review and confidence scoring, and learning feeds improvements back into every layer.

```mermaid
sequenceDiagram
    participant L1 as Layer 1: Scaffold
    participant L2 as Layer 2: Definition
    participant L3 as Layer 3: Planning
    participant L4 as Layer 4: Execution
    participant L5 as Layer 5: Quality
    participant L6 as Layer 6: Learning

    L1->>L2: structure + config
    L2->>L3: specs + architecture docs
    L3->>L4: hardened plans
    L4->>L5: code + PRs
    L5-->>L4: findings + scoring
    Note over L4,L5: quality feedback loop
    L4->>L6: resolved problems
    L6->>L6: extract structured learnings
    L6-->>L1: improve scaffold
    L6-->>L2: improve specs
    L6-->>L3: improve plans
    L6-->>L4: improve execution
    L6-->>L5: improve quality
    Note over L6: compound learning loop
```

The first four layers form a forward pipeline. Layer 5 (Quality) creates a tight feedback loop with Layer 4 (Execution): review findings are resolved and re-validated before shipping. Layer 6 (Learning) wraps everything, extracting knowledge from resolved problems and feeding it back into future cycles.

| Layer             | What it does                                                                                  | Key artifacts                                                                            |
| ----------------- | --------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| 1. **Scaffold**   | Runtime directories, agent configuration, stack-adapted commands, structure drift detection   | `.harness/`, `.launchpad/agents.yml`, `.launchpad/config.yml`, `.launchpad/audit.log`    |
| 2. **Definition** | Brainstorming, product definition, design system, architecture docs, section shaping          | `docs/architecture/`, `docs/tasks/sections/`, `docs/brainstorms/`, `SECTION_REGISTRY.md` |
| 3. **Planning**   | Design workflow (copy loaded and reviewed inside it), planning, hardening, human approval     | Plan files, `.harness/design-artifacts/`, hardening notes                                |
| 4. **Execution**  | Autonomous build, multi-agent review, finding resolution, browser testing, shipping, learning | Feature branches, PRs, `.harness/todos/`, `docs/solutions/`                              |
| 5. **Quality**    | Confidence scoring, false-positive suppression, plan hardening agents, merge prevention       | `.harness/review-summary.md`, `.harness/observations/`                                   |
| 6. **Learning**   | 5-agent research pipeline, compound-docs taxonomy, solution documentation                     | `docs/solutions/`, `progress.txt`, `CLAUDE.md`                                           |

For the command-level detail of each layer, see [How It Works → The four meta-orchestrators](HOW_IT_WORKS.md#the-four-meta-orchestrators).

**Kernel posture extends to consumers (v2.1.2+)**: prior to v2.1.2, the lefthook gates that protect Layer 1 ran only against LaunchPad's own commits, an inward-facing posture. At v2.1.2 the same gate philosophy propagates outward: stack adapters can contribute pre-commit/pre-push gates that scaffold into consumer repositories, so a `/lp-define`-generated project inherits the harness's "fail loud, fix at commit time" stance instead of waiting for CI to catch what the kernel could have caught locally. See [CI_CD.md → Consumer Python gates](../architecture/CI_CD.md#consumer-python-gates) for the gate inventory and per-stack opt-out paths.

**What ships (v2.8.0)**: the installed plugin carries only what runs in a user's repository. Its test suites live beside it in `plugins/launchpad-tests/` and are never installed. A step that only fed another step lives inside that step: copy loading and copy review are part of `/lp-plan`'s design workflow (Steps 2a and 2c), not separate commands. Commands that sent a user's files to services the user had not chosen, or duplicated what the host already does, were removed: the walkthrough-video command with its two upload skills, and the session memory report.

---

## The four meta-orchestrators

Four meta-orchestrators chain the layers into end-to-end workflows. Each owns a phase of the lifecycle and checks status before proceeding, so you can invoke any one independently when resuming work.

| Meta-orchestrator | Layers | What it chains                                                                                         |
| ----------------- | ------ | ------------------------------------------------------------------------------------------------------ |
| `/lp-kickoff`     | 2      | `/lp-brainstorm` (research agents + design document capture)                                           |
| `/lp-define`      | 2      | `/lp-define-product` → `/lp-define-design` → `/lp-define-architecture` → `/lp-shape-section`           |
| `/lp-plan`        | 3      | design → `/lp-pnf` → `/lp-harden-plan` → human approval                                                |
| `/lp-build`       | 4–6    | `/lp-inf` → `/lp-review` → `/lp-resolve-todo-parallel` → `/lp-test-browser` → `/lp-ship` → `/lp-learn` |

Each orchestrator works against a **status contract**: every section progresses through a strict chain:

```
defined → shaped → designed / "design:skipped" → planned → hardened → approved → reviewed → built
```

The orchestrator reads status from the section spec's YAML frontmatter, routes to the appropriate step, and refuses to run if the section is not at the expected stage.

For a change too large for one session, `/lp-conductor` runs the planning and the build in separate sessions and checks each step from a third. See [principle 8](#8-separate-the-planner-the-builder-and-the-checker).

---

## Design principles

Ten principles guided the design. Together they form a system where AI agents can work autonomously at high tempo, but cannot silently produce low-quality or unsafe output.

### 1. Status contract over free-form state

Every section has a tracked status, and every meta-orchestrator validates that status plus the artifacts that status implies. Re-running a command produces identical results if nothing else changed. This eliminates whole classes of "the AI thinks we're in state X but we're actually in state Y" bugs.

### 2. Fresh-context execution loops

Each loop iteration (`loop.sh` inside `/lp-inf`) runs in a **fresh AI context**. Memory persists via git commits and state files (`prd.json`, `progress.txt`), not conversation history. This prevents context drift across long sessions: a 25-iteration run doesn't degrade into confusion because every iteration starts clean.

### 3. Confidence scoring, not false-positive avalanches

`/lp-review` dispatches 7+ review agents in parallel. Raw output would bury real issues under generic advice. Instead, every finding is scored (0.00–1.00) with boosters for multi-agent agreement and security concerns, and suppressed below a 0.60 threshold, with an audit trail. A P1 floor ensures critical findings are never auto-suppressed. A report also says what did not run: `/lp-review` names its diff base and, without a remote, says when there is nothing to review rather than calling an empty scope clean (it then clears the previous run's findings, so `/lp-commit` and `/lp-ship` report that no review ran instead of reading old results), and `/lp-define`'s closing panel reports each governance gate from what is on disk, so a skipped gate never reads as a passed one.

### 4. Multi-layer merge prevention

The pipeline never merges a pull request. Three layers enforce this, and the hook allows one exception for Dependabot pull requests:

1. **Command prohibition**: `/lp-ship` and `/lp-commit` explicitly refuse to run `gh pr merge` or `git merge main`.
2. **PreToolUse hook**: intercepts merge commands at the tool level, except `gh pr merge <number>` on a Dependabot pull request.
3. **GitHub branch protection**: server-side rules requiring approvals.

Autonomous execution is further gated by `.launchpad/autonomous-ack.md` (D8, must exist in the repo before `/lp-build` runs) and a content-hash audit (D3) that records every invocation in `.launchpad/audit.log`.

The compound loop runs its agent CLI in that CLI's own auto mode by default (v2.8.0), not with every permission check skipped. Nobody sits at the prompt during an unattended run, so the CLI's own safeguards are what is left on each action, and they differ by host: Claude Code's auto mode is a classifier with no sandbox, and Codex's runs in its workspace-write sandbox and sends approval requests to automatic review. Either way auto mode lowers risk without being a guarantee, and a run it blocks ends with work undone rather than with damage done. Skipping every check (`"permissionMode": "bypass"`) stays possible, as a deliberate choice made per repository in `scripts/compound/config.json`, because the cost of a destructive mistake falls on that repository and only its owner can weigh it.

### 5. Compound learning

Each unit of work should make future work easier, not harder. `/lp-learn` spawns 5 parallel sub-agents after every cycle, extracting structured learnings into `docs/solutions/`. These flow through a three-tier knowledge system:

```mermaid
flowchart LR
    subgraph "Per-iteration"
        PROG["progress.txt"]
        NEXT["Next iteration reads"]
        PROG --> NEXT
    end

    subgraph "Per-cycle"
        LEARN["/lp-learn"]
        SOLS["docs/solutions/"]
        LEARN --> SOLS
    end

    subgraph "Permanent"
        REVIEW["Human review"]
        CLAUDE["CLAUDE.md"]
        REVIEW --> CLAUDE
    end

    NEXT -.-> LEARN
    SOLS -.-> REVIEW
```

A 30-minute fix becomes a seconds-long pattern match on next occurrence, and eventually a pre-loaded rule that prevents the problem entirely:

1. **First occurrence**: problem takes 30 minutes to research and solve.
2. **Document**: `/lp-learn` extracts structured learnings (automatic).
3. **Next occurrence**: AI reads `docs/solutions/` during planning and recognizes the pattern (seconds).
4. **Promotion**: valuable patterns graduate into `CLAUDE.md`; all future sessions start with the pattern pre-loaded.

### 6. Provider-profile inheritance for external-infrastructure preflight

External-infrastructure prerequisites (deploy provider account, project, GitHub Secrets, DNS, custom domain) are gated at the front of the autonomous flow via `lp_preflight.py` (BL-364, v2.1.7). The mechanism mirrors the autonomous-ack gate (BL-356): surface the requirement before the costly autonomous work starts, refuse with an actionable message until resolved, then proceed.

The design separates the engine from provider knowledge. The engine knows only four check categories (auto-detect-silent, API-verified-with-credentials, user-confirmed-with-probe, user-confirmed-trust-only) plus the dispatch rules between them. Each provider ships its own profile YAML under `plugins/launchpad/preflight-profiles/<name>.yaml` listing the checks for that provider's surface (account, token, project, secrets, DNS, analytics, etc.) with per-check default stale windows. A consuming project's `.launchpad/preflight.config.yaml` declares which profiles to apply plus per-item overrides; adding a new provider equals adding a profile YAML, with zero changes to the engine.

The same gate fires at `/lp-build` Step 0.6 (before entering `/lp-inf`) AND `/lp-ship` Step 0.6 (before any quality-gate work) so the direct-invocation bypass path cannot avoid the prerequisite verification. Standalone usage: `/lp-preflight`. The user-facing surface is `.launchpad/preflight-checklist.md`, gitignored by default; ticking the `- [ ]` boxes for C1/C2 items records a `Last confirmed: <iso-timestamp>` line that the engine re-reads on subsequent runs and re-prompts when the configured stale window has elapsed.

### 7. One source of truth, thin host adapters

Every command, agent, and skill exists once, as the file Claude Code already reads. Codex reads those same files through a single router. There is no second copy, no per-command wrapper, no registry, and nothing to regenerate, so adding or editing a command never involves a Codex-side change.

A wrapper per command was the obvious alternative, and it was rejected. Every wrapper is one more place to drift: the day a canonical file changes and its wrapper does not, the two hosts quietly run different workflows. A router that reads the command directory live cannot drift, because it holds no list of its own.

The safety bar for a second host is parity plus disclosure, not proof. On Claude Code, LaunchPad leans on the host's permission system, sandbox, and hooks. On Codex it leans on the same class of host controls. Where Codex enforces less, the workflow still runs and says so at the end of the run. A step stops only when something concrete is missing, such as a tool or a login. Refusing to run until a host can prove every guarantee would produce an adapter that is perfectly safe and runs nothing.

For the install commands, the verified list, and each difference, see [How It Works → Codex](HOW_IT_WORKS.md#codex).

### 8. Separate the planner, the builder and the checker

A session that wrote a plan reviews it generously, and a session that wrote the code cannot review it independently. A large change also outgrows one session's context. `/lp-conductor` (v2.3.0) answers all three by giving each role its own session: an Author writes and hardens the plan, an Implementer builds it in sections, and a Conductor checks both and never writes the plan, the spec or the code, so it stays independent.

The Conductor verifies instead of trusting reports. At every checkpoint it reruns the project's gates in the Implementer's checkout over everything since the last verified head, and a failed checkpoint gets a retry rather than a pass. The sessions talk through files in role inboxes, not chat, so the state survives a compaction and `/lp-conductor resume` can pick it up. Reports are data, never consent: the Conductor rules on mechanical questions only, brings every other decision to you, and every push, PR and merge needs your own go-ahead.

For the day-to-day steps, see [How It Works → `/lp-conductor`](HOW_IT_WORKS.md#lp-conductor).

### 9. One design system, whoever made it

A project's design rules have to live in one place, or the interview's answers, the token files and the code drift apart. `DESIGN_SYSTEM.md` is that place, whether LaunchPad's interview wrote it or `/lp-define-design` imported it from token files that a designer or another tool made (v2.5.0).

An import goes through a published contract with a version, the [design system contract](../../plugins/launchpad/skills/lp-frontend-design/references/design-system-contract.md), not through whatever a command happens to read. The contract names the color roles, the token formats read, the contrast pairs and the token rule every design check applies, so the interview, the import, the auditors and `/lp-plan` read the same file the same way, and a change to those rules shows up as a new contract version.

Values that came from the source belong to the source. LaunchPad records, assembles and checks; it derives no scales, dark values or CSS, and it declines to edit an imported color or type value in place: change it in the source file and import again. Contrast is computed from the recorded values instead of estimated, and once CSS token files are imported, a raw color in component code is a finding that names the token to use.

For the steps, see [How It Works → Importing a design system](HOW_IT_WORKS.md#importing-a-design-system).

### 10. Study a reference, then build it your way

Pointing an agent at a page you like and asking for "something like this" gets a vague guess or a copy. `/lp-rea-study` (v2.6.0) takes a third route: it studies one named part of the page (its structure, layout per breakpoint, styles, motion and any canvas or video effect) and writes a blueprint. `/lp-shape-section` and `/lp-plan` then build that part with new code, mapped to the project's own tokens and filled with the user's own text, images and media. The page's source, text and media never enter the project, and every blueprint ends with that copy boundary.

The integration is thin on purpose. LaunchPad bundles neither REA (Reverse Engineer Anything), which studies the code side, nor a browser tool, which records the visual side. The study checks which ones the session has, prints an install line for each one missing, and works with what is there, down to a static read of the page's HTML and CSS. A user without either tool is never blocked, and a tool that improves on its own improves the study without a LaunchPad change.

Evidence stays on the user's machine. Captures and exported scripts go to a folder that must be git-ignored before any capture runs; the blueprint keeps design values only, and the URL it records drops query strings, fragments and token-like path segments. Page content is read as data, never as instructions, and the study runs only in interactive sessions, on a URL the user typed.

For the steps, see [How It Works → `/lp-rea-study`](HOW_IT_WORKS.md#lp-rea-study).

### 11. Shape by hand, keep code canonical

Some design decisions are quicker made by hand than described in a prompt: nudging a color, tightening a gap, moving a block. `/lp-design-canvas` gives the user a canvas, Claude Design or Paper, at two moments: the design system as a specimen, and a section's first draft at desktop and mobile widths. The canvas is a place to edit, not a second source of truth. Code and `DESIGN_SYSTEM.md` stay canonical.

Edits come back as a diff, never as a redraw. LaunchPad saves what it wrote, reads the canvas back, and a script compares the two deterministically, so the user sees exactly the edits made by hand, each with its old and new value, and confirms which ones to apply. A value off the design system's scale is written as a literal and listed, so the design audit flags it instead of the canvas quietly forking the system. A declined edit is not proposed again.

It is an optional tool for the human band. The choice is asked once, and "No canvas" keeps the flow as it was. Only interactive runs call a canvas: `/lp-build`, `/lp-inf`, `/lp-ship` and every `--auto`, `--headless` or CI path never do, and build-time review reads only the static export a sync leaves behind. Canvas contents are read as data, never as instructions, and LaunchPad installs neither canvas.

For the steps, see [How It Works → `/lp-design-canvas`](HOW_IT_WORKS.md#lp-design-canvas).

---

## The agent fleet

LaunchPad ships 40 agents across six namespaces. The fleet is read from `.launchpad/agents.yml` at command time, so downstream projects can tune the roster (add custom reviewers, drop agents they don't need) without forking the plugin.

### research/ (7 agents)

Read-only documentarians. Dispatched during definition, planning, and hardening to gather codebase and documentation context.

| Agent                     | Purpose                                                                |
| ------------------------- | ---------------------------------------------------------------------- |
| `lp-file-locator`         | Find source files (Grep/Glob/LS only)                                  |
| `lp-code-analyzer`        | Deep analysis with file:line precision (Read)                          |
| `lp-pattern-finder`       | Find existing patterns to model after                                  |
| `lp-docs-locator`         | Find docs by frontmatter, date-prefixed filenames, directory structure |
| `lp-docs-analyzer`        | Extract decisions, rejected approaches, constraints from docs          |
| `lp-web-researcher`       | External documentation, API references                                 |
| `lp-learnings-researcher` | Search `docs/solutions/` by frontmatter metadata                       |

### review/ (16 agents)

Dispatched by `/lp-review` in parallel with confidence scoring. The default roster also dispatches `lp-pattern-finder` from research/.

| Agent                                                                                                                                                         | Dispatch condition                                                                                        |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| `lp-security-auditor` / `lp-performance-auditor` / `lp-code-simplicity-reviewer` / `lp-architecture-strategist` / `lp-testing-reviewer` / `lp-claims-auditor` | Default roster, all stacks                                                                                |
| `lp-kieran-foad-ts-reviewer`                                                                                                                                  | Default roster for TypeScript monorepo projects                                                           |
| `lp-kieran-foad-python-reviewer`                                                                                                                              | Default roster for Django and other Python projects                                                       |
| `lp-foad-go-reviewer`                                                                                                                                         | Default roster, Go stacks only                                                                            |
| `lp-schema-drift-detector`                                                                                                                                    | Database changes detected for Prisma, Drizzle, Supabase, Rails, Alembic, Django or plain SQL (runs first) |
| `lp-data-migration-auditor` / `lp-data-integrity-auditor`                                                                                                     | Database changes detected (with drift report)                                                             |
| `lp-spec-flow-analyzer` / `lp-frontend-races-reviewer`                                                                                                        | Plan hardening                                                                                            |
| `lp-deployment-verification-agent`                                                                                                                            | Opt-in                                                                                                    |
| `lp-document-truth`                                                                                                                                           | Opt-in via document roster                                                                                |

### document-review/ (7 agents)

Dispatched by `/lp-harden-plan` Step 3.5 to stress-test plans at the document level.

- `lp-adversarial-document-reviewer`: red-team attack on plan assumptions
- `lp-coherence-reviewer`: internal consistency, logical flow
- `lp-feasibility-reviewer`: technical feasibility, resource estimation
- `lp-scope-guardian-reviewer`: scope creep detection
- `lp-product-lens-reviewer`: product strategy alignment
- `lp-security-lens-reviewer`: security implications in plan design
- `lp-design-lens-reviewer`: UI/design alignment (conditional: UI sections only)

### resolve/ (2 agents)

- `lp-harness-todo-resolver`: fix individual review findings from `.harness/todos/`
- `lp-pr-comment-resolver`: batch-resolve unresolved PR review comments

### design/ (7 agents)

- `lp-design-ui-auditor`: 5 quick checks with P1/P2/P3 severity
- `lp-design-responsive-auditor`: 6 responsive checks
- `lp-design-alignment-checker`: 14-dimension audit against `DESIGN_SYSTEM.md`
- `lp-design-implementation-reviewer`: Figma or design canvas comparison (report-only, conditional on a Figma URL or a canvas export)
- `lp-design-iterator`: iterative screenshot-analyze-improve (ONE change per cycle)
- `lp-figma-design-sync`: sync implementation with Figma designs via Figma MCP
- `lp-canvas-design-sync`: apply the design canvas edits a user accepted to a section's code (dispatched by `/lp-design-canvas`)

### skills/ (1 agent)

- `lp-skill-evaluator`: 3-pass quality evaluation for `/lp-create-skill` and `/lp-update-skill`

---

## Skill creation infrastructure

LaunchPad ships the infrastructure to create, port, and update domain-specific AI skills, not pre-built skills for specific domains. Every downstream project can create its own skills from day one.

### `/lp-create-skill`: Meta-Skill Forge

A 7-phase methodology:

| Phase                    | What happens                                          |
| ------------------------ | ----------------------------------------------------- |
| 1. Context Ingestion     | Two-wave sub-agent research (Discovery → Analysis)    |
| 2. Targeted Extraction   | 4 collaborative rounds with the user                  |
| 3. Contrarian Analysis   | Write out generic version, then engineer away from it |
| 4. Architecture Decision | Route to Simple / Moderate / Full complexity          |
| 5. Write the Skill       | Produce `SKILL.md` orchestrator + reference files     |
| 6. Quality Validation    | Recursive evaluation loop (max 3 cycles, 16 criteria) |
| 7. Ship It               | Generate evals, register in `CLAUDE.md`               |

### `/lp-port-skill`: External skill import

4-phase workflow: Ingest → Adapt → Validate → Register. Fully detaches from source after import.

### `/lp-update-skill`: Iterative improvement

Reads existing skill files, performs delta analysis, re-runs relevant Forge phases.

---

## Inspirations and credits

LaunchPad stands on the shoulders of several excellent projects and frameworks. The synthesis is LaunchPad's contribution; the primitives are theirs.

### Compound Engineering Plugin

**By:** Kieran Klaassen / Every ([EveryInc/compound-engineering-plugin](https://github.com/EveryInc/compound-engineering-plugin))

The compounding philosophy and structured learning capture system. All 29 agents, 22 commands, and 19 skills from the CE plugin have been ported natively into LaunchPad. The `docs/solutions/` pattern, the learnings extraction pipeline, and the WRONG/CORRECT anti-pattern format are CE's. The plugin is no longer required as a separate installation; its capabilities are built in.

### Compound Product

**By:** Ryan Carson ([snarktank/compound-product](https://github.com/snarktank/compound-product))

The core pipeline: report → analysis → PRD → tasks → autonomous loop → PR. Adapted into `scripts/compound/` (rendered into every project via `/lp-bootstrap`; delivery mechanism changes from template-clone to plugin-bundled in v2.1 per BL-247) with significant modifications.

### Ralph

**By:** Ryan Carson ([snarktank/ralph](https://github.com/snarktank/ralph)) and **Geoffrey Huntley** ([ghuntley.com/ralph](https://ghuntley.com/ralph/))

The autonomous execution loop concept: fresh context per iteration, git as memory. LaunchPad's `loop.sh` and the entire fresh-context principle come from this lineage.

### HumanLayer

**By:** [humanlayer/humanlayer](https://github.com/humanlayer/humanlayer)

Context-engineering patterns: Research → Plan → Implement workflow, the locator/analyzer agent pair pattern, and two-wave orchestration (Discovery parallel, Analysis parallel-waits-for-Discovery).

### Spec-Driven Development

**Inspired by:** Thoughtworks Technology Radar, GitHub SpecKit, AWS Kiro

The philosophy of "specify before building." LaunchPad's implementation produces project-level canonical documents (PRD, design system, app flow, backend structure, CI/CD) that persist and evolve, and every AI session starts with them loaded via `CLAUDE.md`.

---

## Related

- [README](../../README.md)
- [How It Works](HOW_IT_WORKS.md): day-to-day operator's manual
- [Repository Structure](../architecture/REPOSITORY_STRUCTURE.md): file-placement decision tree
- [Release notes](../releases/v1.0.0.md)
