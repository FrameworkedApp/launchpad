# External tool check

> **Loaded when:** a command needs an external tool that the shell Step 0 cannot see.

Some commands use optional tools that LaunchPad does not bundle: agent tools from another server, or a program the user installs. The shell Step 0 (`plugin-prereq-check.sh`) cannot see agent tools, because tool presence is visible only to the model. The main session therefore runs this check itself, in the five parts below, in order, for each row the command names.

The lines this check prints are stage output for the user. They are not `.launchpad/audit.log` entries.

## Config gate

Read the row's config key with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/plugin-config-loader.py" --section design`. A value that does not select the tool skips it: print nothing for that tool and go on. Print any warning the loader gives for the key.

## Presence

Apply the row's "Present when" test. Hosts may defer their tool lists: when the tool is not in the visible list, run the host's tool search for the name ending before calling the tool absent. Match by the end of the tool name, never by a host prefix, because prefixes differ between hosts and install routes.

## Readiness

Apply the row's "Ready when" test: one cheap call, usually the first real call of the step. A tool that is present but does not answer is treated as absent for this run.

## Interactivity

Skip the tool when either of these holds:

- the arguments of the command, or of the command that called it, contain `--auto` or `--headless` as an exact token;
- the `CI` environment variable is set to anything other than empty, `0` or `false` (any letter case).

These tools open pages and ask the user questions, so they run only in interactive sessions.

## On failure

When a selected tool is absent or not ready, print the row's install line once, then one line in the form `<Step label>: skipped, <reason>`, and continue with what remains. The install line is for the user: the agent does not open the link and does not install anything. Never block the parent step.

## Rows

A new tool is added as a row, with its config value in the loader and its stage in the command that uses it; existing rows do not change.

| Tool         | Config key and values                         | Present when                                                                                    | Ready when                                                                     | Install line                                                                                                                                                                          | Step label       |
| ------------ | --------------------------------------------- | ----------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------- |
| REA          | `design.reference_capture`: `auto`, `rea`     | a tool whose name ends in `capture_browser_scenario` is present                                 | the study's first REA call answers (REA's skill asks for no diagnostics first) | `REA is not installed in this session. Install steps: https://github.com/morluto/rea/blob/main/docs/getting-started/installation.md (use one install route), then restart the agent.` | `Code capture`   |
| Browser tool | `design.reference_capture`: `auto`, `browser` | `command -v agent-browser` succeeds, or a tool whose name ends in `browser_navigate` is present | the first navigation succeeds                                                  | `Install agent-browser (npm install -g agent-browser && agent-browser install) or the Playwright MCP server for your agent host, then restart the agent.`                             | `Visual capture` |
