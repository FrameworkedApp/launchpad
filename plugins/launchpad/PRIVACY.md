# LaunchPad privacy statement

Effective date: 2026-12-09

LaunchPad is a plugin for Claude Code and Codex published by Frameworked LLC. Contact: support@frameworked.app.

## What Frameworked receives

Nothing. Frameworked operates no service that the plugin contacts. The plugin has no account, no sign-in, no remote analytics and no crash reporting, and it sends nothing to Frameworked.

## What stays on your machine

LaunchPad stores everything it writes on your computer, in the repository you run it in, or in a cache folder in your home directory. LaunchPad itself sends none of it to Frameworked. The agent you run and the services under [Third parties](#third-parties) receive the content they read or are given, as that section describes. What LaunchPad stores:

- The docs, configuration, plans, reports and review findings it writes into the repository.
- Local telemetry: JSON Lines files under `.harness/observations/` that record which pipeline steps ran. LaunchPad never uploads them. Git ignores them by default (the `.harness/.gitignore` that LaunchPad installs), so they are not committed unless you change that. The agent you run can read them like any other file in the repository.
- An audit log at `.launchpad/audit.log` that records, for each autonomous run, the time, your git user name, the commit and the command. It is ignored by git by default, so it is not committed unless you choose to track it.
- The template cache at `~/.launchpad/template-cache` (or the folder in `LAUNCHPAD_CACHE_DIR`), which holds copies of public templates.
- The identity values you type into `/lp-pick-stack` or `/lp-update-identity` (project name, copyright holder, email address, repository URL). They are written into that repository's own files, such as `LICENSE`, `README.md`, `CONTRIBUTING.md` and `SECURITY.md`, and become public if you publish the repository.

## Credentials

LaunchPad never asks for a password and stores no credentials. The compound loop reads key-shaped variables (such as `*_API_KEY` and `*_TOKEN`) from the repository's `.env.local` into its own environment, where the agent CLI you chose can read them. `/lp-preflight` sends each deploy token only to its own provider, to check that it is valid.

## Third parties

LaunchPad contacts outside services only when you run a command that needs them. Requests to a service you have an account with use your own credentials: your deploy tokens, your `git` and `gh` login, and the LLM key you set. Some requests need no credentials: cloning public templates, and the DNS lookups `/lp-preflight` makes with `dig`. Each service handles what it receives under its own terms and privacy policy:

- Cloudflare, Vercel and Netlify, to check deploy tokens and projects (`/lp-preflight`).
- GitHub. With your own `git` and `gh` login: pushing branches, opening pull requests and posting comments, reading pull request and issue details, and listing the names of your repository's Actions secrets. Without credentials: cloning public templates.
- The DNS resolver your machine uses, which receives the domain names `/lp-preflight` looks up with `dig`.
- The LLM provider whose key you set (Vercel AI Gateway or another endpoint you name, Anthropic, OpenAI or OpenRouter), which receives the text of the report the compound loop analyzes.
- The provider of the agent you run LaunchPad in and of the agent CLI the compound loop runs (Claude Code or Codex), which receives your prompts, the repository content the agent reads, and the web searches and page fetches its research agents make, under that provider's terms. The compound loop's learning step puts `docs/architecture/PRD.md` and `.launchpad/scaffold-receipt.json` into its prompt when they exist.

## Retention

Frameworked keeps nothing. The files LaunchPad writes stay until you delete them; removing the plugin does not remove them. Third parties keep what they receive under their own terms.

## Turning off telemetry

Set `telemetry: off` in `.launchpad/config.yml`. LaunchPad then writes no telemetry files in that repository.

## Children

LaunchPad is a developer tool and is not directed at people under 18.

## Changes to this statement

Changes are published in this file in the LaunchPad repository, with a new effective date, and noted in the release notes of the version that carries them.
