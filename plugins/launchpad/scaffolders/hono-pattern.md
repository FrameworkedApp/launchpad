---
stack: hono
pillar: Backend Edge-native TS
type: orchestrate
last_validated: 2026-12-08
scaffolder_command: npm create hono@latest <target-dir> -- --template <template> --install --pm npm
scaffolder_command_pinned_version: create-hono@0.20 (framework: hono@5)
---

# Hono — Knowledge Anchor

## Idiomatic 2026 pattern

Hono 5 (5.0.0, released 2026-12-08; 4.13.x is the last v4 line) is the
canonical edge-native TypeScript backend framework, optimized for
Cloudflare Workers, Deno Deploy, Vercel Edge, AWS Lambda, Bun, and Node. The
2026 idiom uses TypeScript-first routing with composable middleware,
type-inferred request/response handlers, and JSX support for HTML rendering
(server-side, not React).

Canonical layout (depends on template):

- `src/index.ts`: Hono app instance + route definitions + export (the
  `nodejs` template splits the app into `src/app.ts` and starts the server
  from `src/index.ts`)
- `src/middleware/` — custom middleware (auth, logging, CORS)
- `src/routes/` — route modules grouped by resource (modular pattern via
  `app.route('/users', usersRouter)`)
- `cloudflare.config.ts` + `vite.config.ts` (Cloudflare Workers template;
  bindings are declared in `cloudflare.config.ts` through `cf/config`, and the
  template ships no `wrangler.jsonc`) or `Dockerfile` (Node container)
- `tsconfig.json` with `"jsx": "react-jsx"` + `"jsxImportSource": "hono/jsx"`
  for JSX rendering
- `package.json` with `hono@^5` + adapter deps
- `AGENTS.md` (written by every create-hono 0.20 template)

Routing pattern: `app.get('/path', handler)`, `app.post(...)`, with
`c.req`/`c.res`/`c.json()` context helpers. Request validation via
`@hono/zod-validator` + Zod schemas, or `@hono/standard-validator` when the
schema library should stay swappable (Standard Schema: zod / valibot / arktype).
RPC client generation via Hono's built-in type-export
(`type AppType = typeof app`).

Version pins: `hono@^5.0.0` (ESM only; Node 22.12+), `@hono/zod-validator@0.9.x`
(requires `hono >=4.11.2`; peers `zod ^3.25 || ^4`), `zod@4.x`. The templates
also pin `typescript@^7.0.2` and `@hono/cli@^1.0.0`. Adapter pins vary per
template: Node uses `@hono/node-server@2.1.x` (Node 20+ in its own engines;
peers `hono ^4 || ^5`). The Cloudflare Workers template uses the `cf` CLI
(`cf@^1.0.0-rc`) with `@cloudflare/vite-plugin@^2.0.0-rc` and generates the
`Env` type from `cloudflare.config.ts` with `cf workers types` (the template's
`npm run typecheck`). Runtime adapters that v4 bundled (`hono/bun`,
`hono/aws-lambda`, `hono/vercel` and the others) are separate `@hono/*`
packages in v5.

## Scaffolder behavior

`npm create hono@latest <target-dir> -- --template <template> --install --pm npm`
runs the official Hono CLI. There is NO `--yes` flag; non-interactivity comes
from supplying the `[target]` positional, `-t/--template` and `-i/--install`
(see the install note below). Supported flags: `-t, --template`,
`-i, --install`, `-p, --pm <pnpm|bun|deno|npm|yarn>` (defaults to npm),
`-o, --offline`.

Template options (11, enforced via commander `.choices()`, so an unlisted name
hard-errors): `aws-lambda`, `bun`, `cloudflare-workers`, `deno`, `fastly`,
`lambda-edge`, `netlify`, `nextjs`, `nodejs`, `vercel`, `x-basic`. create-hono
0.20 merged the former `cloudflare-workers+vite` and `cloudflare-pages`
templates into `cloudflare-workers`, so those two names now hard-error. The
scaffolder writes:

- `src/index.ts` skeleton with one example route (`main.ts` for `deno`,
  `netlify/` for `netlify`, `app/` for `nextjs` and `x-basic`)
- `package.json` with framework + adapter pins
- `tsconfig.json` configured for the target runtime
- Adapter-specific config (`cloudflare.config.ts` and `vite.config.ts` for
  Workers, `wrangler.jsonc` for `x-basic`, `fastly.toml`, `netlify.toml`,
  `deno.json`, etc.; the `vercel` template ships no `vercel.json`)
- `pnpm-workspace.yaml` (pnpm build-script allowlist) in every template except
  `bun`, `deno` and `netlify`
- `AGENTS.md` in every template
- `.gitignore` (all templates except `deno` and `fastly`)
- `README.md` with template-specific dev/deploy instructions (all templates
  except `netlify` and `x-basic`)

It installs dependencies only when `-i/--install` is passed, but without that
flag it does not skip the step: it prompts "Do you want to install project
dependencies?" (default yes) for every template except `deno` and `netlify`.
There is no `--no-install`, so a headless run that wants no prompt must pass
`--install`; `--pm` is consulted only after the install answer. It does NOT
initialize git. Lockfile materializes during the install step. Where a template
has a `src/` directory it holds only the entry file (plus `app.ts` in `nodejs`);
`src/routes/` and `src/middleware/` above are convention you add, not
scaffolder output.

## Tier-1 detection signals

- `package.json` with `"hono"` in dependencies
- `src/index.ts` (or `src/app.ts`) containing `new Hono(` constructor
  invocation
- `cloudflare.config.ts` importing from `cf/config` (current Workers template),
  or `wrangler.jsonc` / `wrangler.json` / `wrangler.toml` (older Workers
  projects and the `x-basic` template); a strong signal when paired with a
  hono dep
- `@hono/node-server` in dependencies, the strongest signal for Node-hosted Hono
- Import statements `from "hono"`, `from "hono/jsx"` or `from "@hono/<runtime>"`
  across `src/`

## Common pitfalls + cold-rerun gotchas

- v4 to v5 breaking changes, per the upstream `docs/MIGRATION.md`: `hono` is
  ESM only (the CommonJS build is gone; Node 22.12+ is required, and
  `require('hono')` still works there); TypeScript `moduleResolution` must be
  `bundler`, `node16` or `nodenext`; runtime adapters moved from `hono/<runtime>`
  to `@hono/<runtime>` packages; `hono/cloudflare-pages` is removed with no
  replacement (use Workers with static assets); deprecated v4 APIs are removed.
  The `@hono/*` adapter packages also work with Hono 4.13.9+, so a v4 project
  can move its imports before upgrading.
- Earlier majors, per the same guide. v3: `c.req` is a `HonoRequest` (use
  `c.req.raw` for the raw `Request`); the old validator middleware is gone;
  serve-static moved to per-runtime adapters; the `Hono` constructor generics
  (`{ Bindings, Variables }`) must be a `type`, not an `interface`. v4:
  deprecated APIs removed (`c.jsonT()`, `c.stream()` and `c.streamText()`,
  `hono/nextjs`, `c.req.cookie()`), and the JSX Renderer `docType` default
  became `true`. Rarely encountered in 2026 but still bites vendored or
  long-dormant code.
- The `cloudflare-workers` template no longer uses Wrangler config or
  `@cloudflare/workers-types`; its tsconfig has an empty `types` array and
  includes `.cloudflare/types`. Bindings live in `cloudflare.config.ts`, and
  the `Env` type comes from `npm run typecheck` (`cf workers types && tsc`).
  Forgetting to re-run it after changing bindings or `compatibilityDate` is the
  modern failure mode. Pass `Env` as `new Hono<{ Bindings: Env }>()`.
- JSX in Hono uses `hono/jsx` runtime, NOT React; importing React JSX
  unintentionally produces runtime errors that look like React mismatches.
- The `[target]` positional, `-t/--template` and `-i/--install` are all required
  for a truly non-interactive run (except `deno` and `netlify`, which have no
  install step); omitting any drops into a prompt. A non-empty target directory
  also prompts ("Directory not empty. Continue?", default no). Passing `--yes`
  errors out as an unknown option: `create-hono` has no such flag.
- RPC client (`hc<AppType>`) requires the type-only export to compile, not
  the runtime app instance; mis-export breaks type inference silently.
- Projects still on Wrangler (`x-basic`, or Workers projects scaffolded before
  create-hono 0.20) use `wrangler` v4.x. `wrangler dev` runs locally by
  default; `--local` and `--remote` both default to false, `--local`
  force-disables all remote bindings, and individual bindings opt into remote
  access with `remote: true` in the Wrangler config.

## Version evolution

- Hono 5 (2026-12-08; create-hono 0.20 the same day): ESM only, Node 22.12+;
  runtime adapters in `@hono/*` packages; `hono/cloudflare-pages` removed;
  `hono/handler` with `defineHandler()`, `defineMiddleware()` and
  `composeHandlers()`; Signals for Hono JSX (`hono/jsx/signal`); Hono CLI 1.0
  and starter templates that write `AGENTS.md`.
- Hono 4 (Feb 2024): SSG helper (`hono/ssg`); Client Components
  (`hono/jsx/dom`); file-based routing; deprecated v3 APIs removed.
- Hono 3 (Feb 2023): `HonoRequest`; `hc` RPC client; new validator plus Zod
  validator middleware; RegExpRouter becomes the fastest router.
- Hono 2 (Jul 2022): Deno and Bun support.

Track upstream `create-hono` releases; templates are added, merged or removed
per minor release, and an unlisted name hard-errors.
