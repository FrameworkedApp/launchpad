---
name: lp-hydrate
description: "Read and present the project backlog from BACKLOG.md as a session briefing"
---

# Hydrate — Session Briefing

Read `docs/tasks/BACKLOG.md` and present its contents to the user.

If BACKLOG.md does not exist, inform the user: "No backlog found. Run a workflow (/lp-build, /lp-commit, or /lp-triage) to generate it."

Run it at the start of a session or any time mid-session. The plugin installs no hooks; a project that wants this briefing at session start adds its own SessionStart hook that calls `scripts/agent_hydration/hydrate.sh`.
