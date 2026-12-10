#!/usr/bin/env bash
# Shared functions for compound product pipeline scripts.
# Source this file: source "$(dirname "$0")/lib.sh"

set -eo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
CONFIG_FILE="$SCRIPT_DIR/config.json"

log() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1"
}

error() {
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] ERROR: $1" >&2
  exit 1
}

# Check common requirements
command -v jq >/dev/null 2>&1 || error "jq is required but not installed. Install with: brew install jq"

# Load config
if [ ! -f "$CONFIG_FILE" ]; then
  error "Config file not found: $CONFIG_FILE. This file should exist at scripts/compound/config.json — re-clone or restore it."
fi

# Read config values
REPORTS_DIR=$(jq -r '.reportsDir // "./docs/reports"' "$CONFIG_FILE")
OUTPUT_DIR=$(jq -r '.outputDir // "./scripts/compound"' "$CONFIG_FILE")
MAX_ITERATIONS=$(jq -r '.maxIterations // 25' "$CONFIG_FILE")
BRANCH_PREFIX=$(jq -r '.branchPrefix // "compound/"' "$CONFIG_FILE")
ANALYZE_COMMAND=$(jq -r '.analyzeCommand // ""' "$CONFIG_FILE")
TOOL=$(jq -r '.tool // "claude"' "$CONFIG_FILE")

# LaunchPad supports Claude Code and Codex, and nothing else. Checked before the
# CLI lookup and the permission mode, so any other tool stops here with this
# message in any mode, whether or not its CLI is installed.
case "$TOOL" in
  claude|codex) ;;
  gemini)
    error "Gemini CLI is not supported. LaunchPad supports Claude Code and Codex: set \"tool\" to \"claude\" or \"codex\" in $CONFIG_FILE."
    ;;
  *)
    error "Unsupported tool \"$TOOL\". LaunchPad supports Claude Code and Codex: set \"tool\" to \"claude\" or \"codex\" in $CONFIG_FILE."
    ;;
esac

# Validate AI tool CLI
command -v "$TOOL" >/dev/null 2>&1 || error "$TOOL CLI not found. Install it or change tool in config.json"

# Permission mode for the agent CLI. "auto" (the default) runs the CLI in its
# own auto mode, which lowers risk: Claude Code's is classifier-based with no
# sandbox, and Codex's runs in its workspace-write sandbox with automatic
# approval review. "bypass" skips every permission check and is an explicit
# opt-in: "permissionMode": "bypass" in scripts/compound/config.json.
# Checked here, at source time, so a bad value stops the calling script before
# any loop starts. The value is compared as JSON, so only the exact strings
# auto and bypass pass (not null, true, "Auto" or "auto" with a newline).
PERMISSION_MODE_JSON=$(jq -c 'if has("permissionMode") then .permissionMode else "auto" end' "$CONFIG_FILE")
case "$PERMISSION_MODE_JSON" in
  '"auto"') PERMISSION_MODE=auto ;;
  '"bypass"') PERMISSION_MODE=bypass ;;
  *) error "Invalid permissionMode $PERMISSION_MODE_JSON in $CONFIG_FILE. Valid values: auto, bypass" ;;
esac
log "Agent CLI: $TOOL, permission mode: $PERMISSION_MODE"

# Load enhancement defaults from config
AMBITION_MODE=$(jq -r '.ambitionMode // false' "$CONFIG_FILE")
EVALUATOR_ENABLED=$(jq -r '.evaluator.enabled // false' "$CONFIG_FILE")
SPRINT_CONTRACT=$(jq -r '.evaluator.sprintContract // false' "$CONFIG_FILE")

# ai_run: pipes a prompt into the configured AI tool, non-interactively, in the
# permission mode set by permissionMode (auto by default, bypass on opt-in).
# Usage: echo "prompt" | ai_run 2>&1 | tee logfile
ai_run() {
  case "$TOOL:$PERMISSION_MODE" in
    claude:auto)
      claude --permission-mode auto --print
      ;;
    claude:bypass)
      claude --dangerously-skip-permissions --print
      ;;
    codex:auto)
      codex exec --approve-for-me "$(cat -)"
      ;;
    codex:bypass)
      codex exec --dangerously-bypass-approvals-and-sandbox "$(cat -)"
      ;;
    *)
      error "Unsupported tool and permission mode: $TOOL, $PERMISSION_MODE. Valid tools: claude, codex. Valid modes: auto, bypass."
      ;;
  esac
}

# Export ai_run, TOOL and PERMISSION_MODE so child scripts can use them
export -f ai_run
export TOOL
export PERMISSION_MODE

# Resolve paths
REPORTS_DIR="$PROJECT_ROOT/$REPORTS_DIR"
OUTPUT_DIR="$PROJECT_ROOT/$OUTPUT_DIR"
TASKS_DIR="$PROJECT_ROOT/docs/tasks"

# Source environment variables (scoped to API keys only)
if [ -f "$PROJECT_ROOT/.env.local" ]; then
  while IFS='=' read -r key value; do
    # Only export API key variables, skip comments and empty lines
    case "$key" in
      \#*|"") continue ;;
      *_API_KEY|*_SECRET_KEY|*_TOKEN|ANTHROPIC_*|OPENAI_*)
        export "$key=$value"
        ;;
    esac
  done < "$PROJECT_ROOT/.env.local"
fi
