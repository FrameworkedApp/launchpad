# LaunchPad

LaunchPad is a plugin for Claude Code and Codex for building software with AI agents inside your own repository. It detects an existing repository's stack and writes its architecture docs, plans work one section at a time, builds with review gates (tests, lint, typecheck and a multi-agent code review), and keeps decisions and context in the repository so the next session starts where the last one stopped. It scaffolds new TypeScript, Next.js and Astro projects, and adapts existing TypeScript, Python, Ruby on Rails and Go repositories.

## Where it runs and what it touches

LaunchPad writes docs, git hooks and configuration into the repository you run it in, runs that project's build and test commands, and can run an agent CLI unattended in a loop. Every one of these is listed in [What it runs, sends and fetches](#what-it-runs-sends-and-fetches).

- Supported in Claude Code (the terminal, the IDE extensions and the desktop app's Code tab) and in Codex.
- The plugin directory may also offer it in Claude chat and Cowork, including on mobile. LaunchPad is not tested or supported there, and in chat its agents and scripts do not run.
- Needs Bash, git and Python 3.11 or later. The compound loop also needs `jq`; commands that open pull requests need the GitHub CLI (`gh`), signed in to your own account.

## Install and first run

In Claude Code, in the repository where you want the commands:

```
/plugin marketplace add github:FrameworkedApp/marketplace
/plugin install launchpad@frameworked
```

Restart Claude Code. In an existing repository, run `/lp-define` first: it detects the stack and writes the docs and the `.launchpad/` configuration the other commands read. In an empty folder, start with `/lp-kickoff`: it brainstorms the idea with you and points you to `/lp-pick-stack`, which picks a stack, and `/lp-scaffold-stack`, which scaffolds it.

## Three examples

Lightest first. Each was run on a small TypeScript repository before release.

1. `/lp-research-codebase How does this project handle errors, from where they are raised to what the user sees?`
   Works in any repository and changes no code. Research agents read the code in parallel and the command writes a findings report under `docs/reports/`, with file and line references.
2. `/lp-define`
   Needs an existing repository. It detects the stack, shows what it will write and asks before writing the architecture docs under `docs/architecture/`, `.launchpad/config.yml` (the project's test, typecheck, lint and build commands) and `.launchpad/agents.yml` (the review roster). In a separate prompt it then offers to add git hooks, CI workflows and the compound loop's scripts; you can say no and add them later.
3. `/lp-review`
   Needs a branch with changes and the roster from `/lp-define`. It runs the stack's review agents over the diff, scores each finding's confidence, and writes the findings that pass to `.harness/todos/`, where `/lp-resolve-todo-parallel` can fix them.

## What it runs, sends and fetches

| #   | Behavior                                                                                                                                                                                                                                                                                                                                                                                                             | When                                                                                                                                           |
| --- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | Runs its own Python and shell scripts, and the project's own test, lint, typecheck and build commands from `.launchpad/config.yml`. Scaffolder commands such as `npm create` are shown to you, not run.                                                                                                                                                                                                              | Commands that build or review                                                                                                                  |
| 2   | Writes docs, `.launchpad/` (including a local audit log that records your git user name, ignored by git by default), `.harness/`, `scripts/compound/`, `scripts/hooks/` and `lefthook.yml` (git hooks run through lefthook).                                                                                                                                                                                         | `/lp-define` and `/lp-bootstrap`, after a consent prompt                                                                                       |
| 3   | Offers (y/N, default no; nothing changes on no) to merge a permission list into `.claude/settings.json` that lets Skill, Bash, Read, Write, Edit, Grep, Glob, Monitor, TodoWrite, WebFetch and WebSearch run without a prompt. That covers every shell command and file write, in every Claude Code session in that project, until you remove the list. `permissionMode` (row 4) does not change it.                 | Only after you create `.launchpad/autonomous-ack.md`                                                                                           |
| 4   | The compound loop runs the agent CLI you chose (`claude` or `codex`) unattended. See [Permission mode](#permission-mode-of-the-compound-loop). The loop exports key-shaped variables from `.env.local` (`*_API_KEY`, `*_SECRET_KEY`, `*_TOKEN`, `ANTHROPIC_*`, `OPENAI_*`) into its environment, where the agent CLI can read them. It commits on a local branch and does not push.                                  | When you run the loop                                                                                                                          |
| 5   | Sends deploy tokens from your environment to api.cloudflare.com, api.vercel.com and api.netlify.com to check them (https only); lists the names of your repository's GitHub Actions secrets with `gh secret list`; looks up DNS records with `dig`.                                                                                                                                                                  | `/lp-preflight`, and the same check at the start of `/lp-ship` and `/lp-build`, for the providers listed in `.launchpad/preflight.config.yaml` |
| 6   | The compound loop's analysis step sends the chosen report's text to the LLM provider whose key you set: Vercel AI Gateway or any endpoint in `AI_GATEWAY_URL`, Anthropic, OpenAI or OpenRouter.                                                                                                                                                                                                                      | The loop's analysis step                                                                                                                       |
| 7   | Clones pinned public templates from github.com into `~/.launchpad/template-cache` (or `LAUNCHPAD_CACHE_DIR`), outside the project, at the commit each pin names.                                                                                                                                                                                                                                                     | `/lp-scaffold-stack`                                                                                                                           |
| 8   | Suggests `pip install` and `npm install -g` lines for tools it can use; never runs them.                                                                                                                                                                                                                                                                                                                             | `/lp-bootstrap`, `/lp-define`, `/lp-test-browser`                                                                                              |
| 9   | Pushes branches, opens pull requests and posts pull request comments with your own `git` and `gh` login; reads pull request and issue details with `gh`. Research agents use Claude Code's own web search and web fetch.                                                                                                                                                                                             | `/lp-ship`, `/lp-commit`, `/lp-resolve-pr-comments`, `/lp-review`, `/lp-research-codebase`, `/lp-test-browser`, research agents                |
| 10  | Keeps telemetry in local files under `.harness/observations/`, never sent anywhere. Turn it off with `telemetry: off` in `.launchpad/config.yml`.                                                                                                                                                                                                                                                                    | Pipeline commands                                                                                                                              |
| 11  | The agent you run LaunchPad in (Claude Code or Codex), and the agent CLI the compound loop runs (`claude` or `codex`), receive your prompts and the repository content they read, and send them to that agent's provider under the provider's terms. The loop's prompts include its progress log; its learning step also includes `docs/architecture/PRD.md` and `.launchpad/scaffold-receipt.json` when they exist. | Every command, and each step of the loop                                                                                                       |

Nothing is sent to Frameworked. LaunchPad never merges a pull request.

## Permission mode of the compound loop

The loop reads `permissionMode` from `scripts/compound/config.json`:

- `auto` (the default, also when the key is absent) runs the agent CLI in its own auto mode: `claude --permission-mode auto`, or `codex exec --approve-for-me`. Auto mode lowers risk and is not a guarantee. In Claude Code it is a classifier-based mode with no sandbox: the agent can still edit files, read the keys the loop exports and run git under your login, including pushing branches. In Codex, `--approve-for-me` runs in Codex's workspace-write sandbox and routes approval requests through automatic review. Claude Code needs a version and model that support auto mode; see [permission modes](https://code.claude.com/docs/en/permission-modes).
- `bypass` skips every permission check. It is an opt-in: set `"permissionMode": "bypass"` in `scripts/compound/config.json`.

Under either mode, a hook that blocks destructive shell commands is worth installing; it matters most under bypass.

## Privacy

LaunchPad runs on your machine. Frameworked operates no service the plugin contacts and receives nothing from it. What LaunchPad writes, including the local telemetry and the audit log, is stored on your machine (in your repository, or the template cache in your home directory), and LaunchPad sends none of it to Frameworked. Content leaves your machine only through the services in the table above, each on your action and under that service's own terms: with your own credentials where the service needs an account, and without credentials for public template clones and DNS lookups. Research agents' web search and web fetch go through the agent you run LaunchPad in (row 9). That includes the agent you run LaunchPad in and the compound loop's agent CLI, which send your prompts and the repository content they read to their provider (row 11). The full statement is [PRIVACY.md](https://github.com/FrameworkedApp/launchpad/blob/stable/plugins/launchpad/PRIVACY.md).

## Limits

- `/lp-define` recognizes a TypeScript repository when it uses Next.js or Astro, or is a monorepo with Next.js, Hono or Prisma. Any other TypeScript or JavaScript repository gets the generic profile, with the commands in `.launchpad/config.yml` left empty for you to fill in.
- `/lp-test-browser` route mapping and `/lp-define-product` assume the Next.js template stack today.
- The compound loop runs Claude Code or Codex, and is tested with Claude Code only. Other agent CLIs are not supported.
- Auto mode needs a Claude Code version and model that support it.

## Troubleshooting

- **A command stops and points you to `/lp-define`.** It checks for `.launchpad/config.yml` or `.launchpad/agents.yml` first. Run `/lp-define` once in that repository.
- **A script says TOML parsing requires Python 3.11.** Your `python3` is older than 3.11. Install Python 3.11 or later and make it the `python3` on your `PATH`.
- **The loop exits with "jq is required".** Install `jq` (`brew install jq` on macOS, your package manager elsewhere).
- **The loop stops after its first iteration with "exited with status".** The agent CLI failed before an iteration ran. Its own message is printed above the error, followed by a hint. In auto mode, when that message shows the CLI rejected the auto-mode flag (an older CLI), update the CLI; otherwise check that the CLI runs, is signed in and can reach its service. Bypass mode, described above, is an opt-in for running without permission checks, not a fix for a failed start.
- **The loop finished but changed nothing.** Auto mode was unavailable (an unsupported model, or turned off by an administrator) or refused every action, so the CLI denied what it would have asked about. Check the loop's log line, which names the tool and mode; update Claude Code or change the model, or opt into `bypass` as described above.
- **`/lp-build` refuses to start.** Autonomous runs need `.launchpad/autonomous-ack.md` in the repository. Create it only if you want unattended builds there.

## Support

- Email: support@frameworked.app
- Issues: [github.com/FrameworkedApp/launchpad/issues](https://github.com/FrameworkedApp/launchpad/issues)
- Security vulnerabilities: report them as [SECURITY.md](https://github.com/FrameworkedApp/launchpad/blob/main/SECURITY.md) describes.

License: MIT. Published by Frameworked LLC.
