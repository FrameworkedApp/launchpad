# Release Process (LaunchPad maintainers)

> **Audience:** LaunchPad maintainers shipping new versions of the plugin and template.
>
> **Not for downstream projects** scaffolded from LaunchPad. The v2.x kernel renderer never ships `docs/maintainers/` to downstream projects (the directory exists only in the LaunchPad source tree). Downstream projects choose their own release process (or none). v2.1 (BL-247) decommissioned the legacy `init-project.sh` flow that historically stripped this directory at init time; pin to v2.0.x for that flow.

Merging a PR that bumps LaunchPad's version releases it. The `release` workflow checks the release commit, creates its annotated tag, publishes the GitHub release from the hand-authored notes and fast-forwards `stable` in one run. Whoever can merge to `main` can release, so the `main` ruleset is the release control. Dispatching the workflow requires write access; a label alone never releases anything.

The Frameworked marketplace installs LaunchPad from `stable` on both hosts. There is no soak window after merge: delay a release by merging its version-bump PR later. `stable` never moves back; fix a shipped release with a new patch.

## How the lane works

The lane has five parts, each with a specific role in this repository:

- **Release workflow** (`.github/workflows/release.yml`): runs on every push to `main`, with `workflow_dispatch` for retries. When `plugin.json` carries a new version, it runs the release checks on that commit, creates an annotated tag on that commit, publishes the GitHub release from the notes file and fast-forwards `stable` with the release deploy key. It is idempotent, queues runs instead of cancelling them and opens a "Release vX.Y.Z failed" issue on failure.
- **Required PR check** (`.github/workflows/version-guard.yml`): runs the same release checks when a PR changes the version. A PR that changes shipped files without a version bump fails unless it has the `no-release` label.
- **Main ruleset** (GitHub ruleset `main`): squash-only merges, linear history and required checks including `version-guard`. Whoever can merge to `main` can release.
- **Protected stable branch** (`stable`, protected by the `protect-stable` and `stable-updates` rulesets): the workflow only fast-forwards it and never moves it back. `stable-updates` refuses every update except a push made with the repository's write deploy key. The `release` environment holds that key as its `STABLE_DEPLOY_KEY` secret, and only jobs on `main` can read it. The marketplace installs from this branch.
- **Notes file** (`docs/releases/vX.Y.Z.md`): hand-written and required before merge; its content becomes the GitHub release body. Inline relative links and images in it are pinned to the tag when the lane publishes; write any other link, including a `/`-rooted one, as a full URL (same-page `#anchor` links work as written).

The shared logic lives in `plugins/launchpad/scripts/plugin-release-lane.py`, with subcommands `checks`, `plan`, `publish` and `pr-guard`.

## Codex checks before merge

Bump `plugins/launchpad/.claude-plugin/plugin.json` and `plugins/launchpad/.codex-plugin/plugin.json` together, then complete these manual checks before merging the release PR. They require a logged-in Codex command line, `jq`, and the release branch or commit in `RELEASE_REF`. This direct install from the LaunchPad repository is the maintainer test route. Users install through the Frameworked marketplace.

```bash
# Install check: install the release candidate and verify the required installed files.
RELEASE_REF=my-release-branch  # the release branch or commit to test
codex plugin marketplace add https://github.com/FrameworkedApp/launchpad.git --ref "$RELEASE_REF" --json
PLUGIN_PATH=$(codex plugin add launchpad@launchpad --json | jq -r '.installedPath')
codex plugin list
test -f "$PLUGIN_PATH/codex/skills/lp/SKILL.md"
test -f "$PLUGIN_PATH/scripts/plugin-codex-router.py"
test -d "$PLUGIN_PATH/commands"

# Help check: run live help and compare its helper inventory with the installed files.
codex exec '$launchpad:lp help'
diff <(find "$PLUGIN_PATH/commands" -maxdepth 1 -type f -name '*.md' -exec basename {} .md \; | sort) <(python3 "$PLUGIN_PATH/scripts/plugin-codex-router.py" inventory --kind command --json | jq -r '.items[].id' | sort)

# Record the host-generated direct entries for this Codex version.
codex debug prompt-input 'list' | grep -o 'launchpad:source-command-[a-z0-9-]*' | sort -u

codex plugin remove launchpad@launchpad --json
codex plugin marketplace remove launchpad --json
```

The install check passes when the plugin advertises `launchpad:lp` and all three installed-path checks exit zero. The help check passes when the transcript contains the helper's raw inventory JSON, the final message is a readable list, and `diff` exits zero. These checks remain manual; a green workflow does not replace them.

Whenever these checks are rerun, record the date, the Codex version and the result under "What is verified on Codex" in `docs/guides/HOW_IT_WORKS.md`. Change the other "As of" and "Last checked" dates in `README.md` and `docs/guides/HOW_IT_WORKS.md` only when the claims they date are rechecked; these two checks cover install and `help` only.

## Why the notes file is required

A tag without hand-authored notes leaves two bad options: accept GitHub's auto-generated diff as the project's first impression of the release, or backfill notes after publication. Writing the notes before merge avoids both. The MemPalace open-source pattern study (`docs/reports/launchpad_reports/2026-04-24-mempalace-open-source-pattern-study.md`, §10 item 8) documents the convention. The `version-guard` check and the `release` workflow enforce it using the same release checks.

## Sequence for a new version `vX.Y.Z`

### 1. Branch, bump both manifests and draft notes

Use any branch name; release detection reads the manifest, not the branch name. For example:

```bash
git switch -c chore/next-release
```

Set both plugin manifests to `X.Y.Z` and create `docs/releases/vX.Y.Z.md` with a top-level `# ` heading. Draft the notes early and refine them as the PR matures. Recommended sections, only when applicable:

- `## Security`: security fixes
- `## Added`: new features
- `## Improved`: enhancements
- `## Documentation`: documentation changes
- `## Internal`: maintenance that does not change external behavior
- `## Upgrading from vX.Y.(Z-1)`: migration guidance
- `## Full changelog`: a link to `CHANGELOG.md`

### 2. Implement and account for accumulated changes

Update the notes to match the actual release. Read what has accumulated since the previous tag, including shipped changes deferred by `no-release`:

```bash
git log vPREV..HEAD -- plugins/launchpad
```

### 2a. Re-validate and re-stamp the OPERATIONS §4 freshness docs (before merge)

The required `version-guard` check runs both freshness gates on version-bump PRs. The `release` workflow runs them again before writing a tag or release:

- `plugin-v2-handshake-lint.py --check-freshness`: catalog/pattern freshness, schema and `knowledge_anchor_sha256` integrity for `scaffolders.yml`, `category-patterns.yml` and `scaffolders/*-pattern.md`.
- `plugin-freshness-check.py --gating`: the full §4 target set, also including `pillar-framework.md`, `SCAFFOLD_HANDSHAKE.md` and `SCAFFOLD_OPERATIONS.md`.

Every `last_validated:` must be within the 30-day window at release time. Re-validation belongs on the release branch before merge. Preview stale files locally:

```bash
python plugins/launchpad/scripts/plugin-freshness-check.py --gating
```

For each flagged file, re-read it and confirm that it still describes current behavior before updating the date. This is a real re-validation, not a date bump:

- Catalog/pattern docs: update `last_validated:` to today. Re-stamping a `*-pattern.md` changes its content hash, so update its matching `knowledge_anchor_sha256` in `scaffolders.yml` in the same commit. The handshake lint prints the expected hash.
- Contract docs: re-stamp `SCAFFOLD_HANDSHAKE.md` and `SCAFFOLD_OPERATIONS.md` in their own dedicated commit, with subject `chore(v2): re-stamp HANDSHAKE/OPERATIONS last_validated, no contract change` and a `Restamp-Affirmation: <prior-SHA> -> <new-SHA>` trailer. Touch only the `last_validated:` frontmatter line, with no body diff.

Confirm both gates pass:

```bash
python plugins/launchpad/scripts/plugin-v2-handshake-lint.py --check-freshness
python plugins/launchpad/scripts/plugin-freshness-check.py --gating
```

Freshness remains advisory on ordinary PRs. It blocks version-bump PRs even when they carry `no-release`.

### 3. Open the PR and pass the release checks

`version-guard` runs on every PR to `main`, including label changes; re-running an older guard run reuses its old labels. If PyPI is down, `version-guard` fails on every PR: re-run it when the outage ends. Both manifests must agree. When the Claude manifest version differs from the PR base, the guard runs the release checks: plain semver, matching manifests, notes with a heading, a version higher than existing plain-semver tags when its tag is absent, then version coherence, leakage and both freshness checks. An existing version tag skips the higher-version check so recovery and reverting a failed bump remain possible. When the version changes to an existing tag, the guard also requires `no-release` for shipped-file changes other than the two manifests; reverting only the manifests, or changing only files outside the plugin tree such as the tests in `plugins/launchpad-tests/`, passes without the label.

### 4. Review and complete the manual Codex checks

Address the review findings and pass the required CI checks, including `version-guard`. Codex and Greptile PR reviews remain advisory. Complete the Codex install and help checks above before merge.

### 5. Squash-merge to `main`

The squash commit is the normal release commit. Merge is the release decision. Wait for this release run before merging the next version bump.

### 6. Let the workflow tag, publish and promote

On the push to `main`, `release` resolves the version's live tag, GitHub release and `stable` state. It checks the release commit before any write, creates an annotated tag on that push's commit, publishes the notes file and fast-forwards `stable` to the tag's commit. It never substitutes a newer `main` head for the push's commit.

If a tag already exists on an earlier `main` commit with the same version in both manifests, that tagged commit supplies the notes and checks. The tag stays untouched and `stable` advances to it. A fully published version already contained by `stable` is a no-op. Runs queue instead of cancelling one another, and retries complete any missing steps.

### 7. Confirm the release

Confirm the `release` run is green, inspect the GitHub release and compare `stable` with the tag's commit:

```bash
gh run list --workflow release.yml --limit 1
gh release view vX.Y.Z
git ls-remote origin 'refs/tags/vX.Y.Z*'
git ls-remote origin stable
```

For an annotated tag, compare `stable` with the peeled `refs/tags/vX.Y.Z^{}` commit, not the tag object's SHA. Then confirm the user install route once on Codex:

```bash
codex plugin marketplace add FrameworkedApp/marketplace
codex plugin add launchpad@frameworked
codex exec '$launchpad:lp help'
codex plugin remove launchpad@frameworked
codex plugin marketplace remove frameworked
```

### 8. Follow through on release housekeeping

Check that subsumed Dependabot PRs close, confirm the expected vulnerability-alert changes when shipping security fixes, and keep `CHANGELOG.md` consistent with the release notes.

## The `no-release` rule

A PR that changes shipped files under `plugins/launchpad/` without changing the version needs the `no-release` label. The test suites live outside the plugin tree, in `plugins/launchpad-tests/`, so a test-only change never needs the label; neither do documentation and workflow changes outside the plugin tree. Pip Dependabot PRs receive it automatically alongside their existing labels.

The label defers shipped changes to the next release; it does not approve the change. Review and other required checks still apply. A version bump always runs release checks regardless of the label. Both manifests must agree in every case.

A fix merged after a failed release carries `no-release` when it keeps the version unchanged. Its merge starts another run that completes the pending release once its checks and state permit it.

A pending release ships the commit its retry selects (see Failure and retry). If that commit includes changes merged with `no-release` after the failed run, they ship too; update the release notes first when one of them belongs there.

## Failure and retry

A run for an untagged version that was rolled back on `main` refuses before any write; close its failure issue by hand.

A failed job opens or comments on `Release vX.Y.Z failed`. If the version is unreadable, the title is `Release failed (version unreadable)`. The body contains the run URL, commit and job conclusions. The run page is the source of truth, including cancellations and timeouts. Close the issue by hand after the failure is resolved; the lane does not close it automatically.

Choose a retry path:

1. Dispatch from `main`: `gh workflow run release.yml --ref main`.
2. Re-run the failed jobs: `gh run rerun <run-id> --failed`.
3. Merge the fix or another change to `main`; the next push retries the version.

Re-running failed jobs keeps the original run's commit, workflow and lane script. A new dispatch from `main` or the next push uses its own, so it can include a merged fix. An existing valid tag still selects the tagged commit for release content and checks. Re-running a run that started before the stable lock cannot move `stable`: its workflow pushes with the job token, which `stable-updates` refuses. Dispatch from `main` instead.

Before its first write, the lane checks the deploy key with a dry-run push to `stable`. A missing key, a read-only or deleted key, or a changed GitHub host key is refused before any write, so nothing is written. Rulesets are evaluated only on a real push, so a ruleset that refuses the key is found at the `stable` push itself. A push refused after the tag and GitHub release exist leaves both in place; once the cause is repaired, a dispatch from `main` moves `stable` only.

Two states require maintainer intervention before retrying:

- `stable` has diverged from the release commit. Repair `stable` (see Stable lock); the lane never forces it or moves it back.
- A draft release exists for the tag. Publish or delete that draft; the lane never edits or publishes a release it did not create.

A tag off `main` or holding another manifest version is also refused and never moved by the lane. The maintainer must repair that tag state: abandon the version and release the next patch, or have an admin briefly lift the `protect-release-tags` ruleset, delete the tag, restore the ruleset, then recreate the tag by the manual recovery path. A release whose tag was deleted needs only the tag recreated at the release's commit by the manual recovery path; creating a tag needs no ruleset lift. A tagged version that can no longer pass its checks, such as one with stale freshness dates, is abandoned by releasing the next patch. A tag left unpublished after `main` moves to a higher version stays unpublished; publish it by hand from its notes with links pinned to the tag, or leave it.

Queue order is not guaranteed. If two bumps merge within minutes and the higher version releases first, the lower version is skipped: its code is already on `stable`, so nothing is lost. Close its failure issue by hand. Waiting for the first `release` run before merging the next bump avoids this case.

## Manual recovery path

Manual tagging is recovery only. The older `v2-release.yml` workflow has its own checks, including requiring the tag's commit to equal the current `main` head, but it runs them only after the tag push. Check out the release commit and run `python plugins/launchpad/scripts/plugin-release-lane.py checks` first. Before tagging, set `VERSION` and `RELEASE_SHA`, fetch `main`, and run the checks below: the commit is the one checked out, is on `main`, and both manifests hold the version. The chain stops at the first failed check; nothing is tagged or pushed unless every check passes. If it stops at the first link with no message, `RELEASE_SHA` is not the full SHA of the checked-out commit.

```bash
VERSION=X.Y.Z
RELEASE_SHA=replace-with-full-main-commit-sha
git fetch origin main
test "$(git rev-parse HEAD)" = "$RELEASE_SHA" && \
git merge-base --is-ancestor "$RELEASE_SHA" origin/main && \
  git show "$RELEASE_SHA:plugins/launchpad/.claude-plugin/plugin.json" | python3 -c 'import json, sys; sys.exit(json.load(sys.stdin).get("version") != sys.argv[1])' "$VERSION" && \
  git show "$RELEASE_SHA:plugins/launchpad/.codex-plugin/plugin.json" | python3 -c 'import json, sys; sys.exit(json.load(sys.stdin).get("version") != sys.argv[1])' "$VERSION" && \
  git tag -a "v$VERSION" -m "LaunchPad v$VERSION" "$RELEASE_SHA" && \
  git push origin "refs/tags/v$VERSION"
```

The tag push runs `verify-v2-ship`, which only verifies the tag; neither it nor a manual dispatch of `v2-release.yml` moves `stable`. After a manual tag, and only while `main` still holds that version, dispatch `gh workflow run release.yml --ref main`: that run publishes the GitHub release and moves `stable` with the deploy key. The dispatch releases the version on `main`, so a tag of an older version is published by hand as described under Failure and retry. Use the [OPERATIONS §7 recovery procedure](../architecture/SCAFFOLD_OPERATIONS.md#7-rollback-procedure-layer-2-f-11--p1-4--layer-3-simplicity-p1-e--scope-p1-2--product-p2-1-compressed) for the older verification path.

## Defense layers

| Layer              | What it enforces                                                                                    | Where                                           |
| ------------------ | --------------------------------------------------------------------------------------------------- | ----------------------------------------------- |
| PR check           | Matching manifests, release checks for bumps, release intent for shipped changes                    | `.github/workflows/version-guard.yml`           |
| Release workflow   | Checks before writes; tag, GitHub release and forward-only `stable` in one run                      | `.github/workflows/release.yml`                 |
| Stable lock        | Only the deploy key in the `release` environment, readable only by jobs on `main`, updates `stable` | `stable-updates` ruleset, `release` environment |
| Maintainer runbook | Editorial notes, re-validation and manual Codex checks before merge                                 | `docs/maintainers/RELEASE_PROCESS.md`           |

## Stable lock

The `stable-updates` ruleset refuses every update to `stable`, a repository admin's included, unless the push uses a write deploy key of this repository. The `release` environment holds the private key as its `STABLE_DEPLOY_KEY` secret and allows only jobs on `main`; the `publish` job of the `release` workflow is the only job that reads it. The `protect-stable` ruleset still refuses deletion and non-fast-forward pushes. The commands below use `gh` with admin access to `FrameworkedApp/launchpad`.

The organization setting that allows deploy keys must stay on; with it off, every release is refused at the key check:

```bash
gh api orgs/FrameworkedApp --jq .deploy_keys_enabled_for_repositories
```

It prints `true`. The repository holds exactly one write deploy key, because the ruleset bypass covers every write deploy key of the repository. Check the keys, the secret's location and the rules on `stable`:

```bash
gh api repos/FrameworkedApp/launchpad/keys --jq '[.[]|{id,title,read_only,created_at}]'
gh api repos/FrameworkedApp/launchpad/environments/release/deployment-branch-policies --jq '[.branch_policies[]|{name,type}]'
gh api repos/FrameworkedApp/launchpad/environments/release/secrets --jq '[.secrets[].name]'
gh api repos/FrameworkedApp/launchpad/actions/secrets --jq '[.secrets[].name]'
gh api repos/FrameworkedApp/launchpad/rules/branches/stable --jq '[.[].type]|sort'
gh api repos/FrameworkedApp/launchpad/rulesets --jq '.[]|select(.name=="stable-updates")|.id'
gh api repos/FrameworkedApp/launchpad/rulesets/ID --jq '{enforcement,include:.conditions.ref_name.include,bypass_actors:[.bypass_actors[]|{actor_type,bypass_mode}]}'
```

Replace `ID` with the id the second-to-last command prints. Expect one key titled `stable-release` with `read_only` false, `[{"name":"main","type":"branch"}]` as the environment's only branch policy, `["STABLE_DEPLOY_KEY"]` under the environment, no `STABLE_DEPLOY_KEY` among the repository secrets, `["deletion","non_fast_forward","update"]` on `stable`, and for `stable-updates` enforcement `active`, include `["refs/heads/stable"]` and bypass actors exactly `[{"actor_type":"DeployKey","bypass_mode":"always"}]`.

### Suspected key exposure

A stolen key can put any commit on top of `stable`, which the marketplace installs from. On any suspicion, delete the key first, then inspect `stable` and rotate:

```bash
gh api repos/FrameworkedApp/launchpad/keys --jq '.[]|select(.title=="stable-release")|.id'
gh api -X DELETE repos/FrameworkedApp/launchpad/keys/KEY_ID
git fetch origin stable --tags
L=$(gh release list --repo FrameworkedApp/launchpad --exclude-drafts --exclude-pre-releases --limit 100 --json tagName --jq '.[].tagName' | sort -V | tail -1)
git log --oneline "$L..origin/stable"
git rev-parse origin/stable "$L^{commit}"
```

Replace `KEY_ID` with the printed id. `L` is the tag of the highest published release, not the nearest tag: the key can create tags but not GitHub releases, so a tag it put on its own commit cannot pass as the baseline. A normal `stable` lists no commit, and the two SHAs match. While a `release` run is between creating the release and pushing `stable`, the SHAs differ with no commit listed; check again once no `release` run is in progress. Repair an unexpected commit by the emergency path below. The key can also push branches that no ruleset protects, so list them with `git ls-remote --heads origin` and delete any you did not create.

The key can also create release tags: `protect-release-tags` blocks updating and deleting `v*` tags, not creating them. List the tags and compare them with the published releases:

```bash
git ls-remote --tags origin 'refs/tags/v*'
gh release list --repo FrameworkedApp/launchpad
```

Delete a tag you did not create by lifting `protect-release-tags` for one push, the same way as the emergency path below. The subshell restores the ruleset when it exits, even if the push fails:

```bash
(
  set -euo pipefail
  ID=$(gh api repos/FrameworkedApp/launchpad/rulesets --jq '.[]|select(.name=="protect-release-tags")|.id')
  test -n "$ID"
  trap 'gh api -X PUT "repos/FrameworkedApp/launchpad/rulesets/$ID" -f enforcement=active' EXIT
  gh api -X PUT "repos/FrameworkedApp/launchpad/rulesets/$ID" -f enforcement=disabled
  git push origin :refs/tags/TAG
)
gh api repos/FrameworkedApp/launchpad/rulesets --jq '.[]|select(.name=="protect-release-tags")|.enforcement'
```

Replace `TAG` with the tag to delete. The last command must print `active`. If it prints anything else, run `gh api -X PUT repos/FrameworkedApp/launchpad/rulesets/ID -f enforcement=active` with the `protect-release-tags` id and repeat the check. Until a new key is in place, releases are refused at the key check and nothing is written.

### Key rotation

Create the new key in a temporary directory that the subshell removes when it exits, even after a failed step; add the key and store it in the environment. Then delete the old key. Never print or paste the private key.

```bash
(
  set -euo pipefail
  K=$(mktemp -d)
  trap 'rm -rf "$K"' EXIT
  ssh-keygen -q -t ed25519 -N '' -C launchpad-stable-release -f "$K/key"
  gh api -X POST repos/FrameworkedApp/launchpad/keys -f title=stable-release -f key="$(cat "$K/key.pub")" -F read_only=false
  gh secret set STABLE_DEPLOY_KEY --env release --repo FrameworkedApp/launchpad < "$K/key"
)
```

If the subshell reports an error, do not delete the old key: delete the new `stable-release` key (the later `created_at`) if it was added, then start again. Otherwise list the keys and delete the old one:

```bash
gh api repos/FrameworkedApp/launchpad/keys --jq '[.[]|{id,title,created_at}]'
gh api -X DELETE repos/FrameworkedApp/launchpad/keys/OLD_KEY_ID
```

Replace `OLD_KEY_ID` with the id of the older `stable-release` key (the earlier `created_at`); skip that line when the old key was already deleted. Then run the checks above: exactly one write key, and the secret only under the environment.

### Emergency path

To move `stable` by hand, lift `stable-updates` for one push. The subshell restores it when it exits, even if the push fails:

```bash
(
  set -euo pipefail
  ID=$(gh api repos/FrameworkedApp/launchpad/rulesets --jq '.[]|select(.name=="stable-updates")|.id')
  test -n "$ID"
  trap 'gh api -X PUT "repos/FrameworkedApp/launchpad/rulesets/$ID" -f enforcement=active' EXIT
  gh api -X PUT "repos/FrameworkedApp/launchpad/rulesets/$ID" -f enforcement=disabled
  git push origin COMMIT_SHA:refs/heads/stable
)
git ls-remote origin refs/heads/stable
gh api repos/FrameworkedApp/launchpad/rules/branches/stable --jq '[.[].type]|sort'
```

Replace `COMMIT_SHA` with the commit `stable` must point to. `git ls-remote` must print `COMMIT_SHA`, since the rules check passes even when the push failed, and the last command must print `["deletion","non_fast_forward","update"]`. A push that is not a fast-forward, such as repairing a diverged `stable`, also needs `protect-stable` lifted, as before the lock. Lift both rulesets for one forced push; the subshell restores both when it exits, even if the push or one restore fails:

```bash
(
  set -euo pipefail
  ID=$(gh api repos/FrameworkedApp/launchpad/rulesets --jq '.[]|select(.name=="stable-updates")|.id')
  PID=$(gh api repos/FrameworkedApp/launchpad/rulesets --jq '.[]|select(.name=="protect-stable")|.id')
  test -n "$ID"
  test -n "$PID"
  trap 'set +e; gh api -X PUT "repos/FrameworkedApp/launchpad/rulesets/$ID" -f enforcement=active; gh api -X PUT "repos/FrameworkedApp/launchpad/rulesets/$PID" -f enforcement=active' EXIT
  gh api -X PUT "repos/FrameworkedApp/launchpad/rulesets/$PID" -f enforcement=disabled
  gh api -X PUT "repos/FrameworkedApp/launchpad/rulesets/$ID" -f enforcement=disabled
  git push --force-with-lease=refs/heads/stable:OLD_SHA origin COMMIT_SHA:refs/heads/stable
)
git ls-remote origin refs/heads/stable
gh api repos/FrameworkedApp/launchpad/rules/branches/stable --jq '[.[].type]|sort'
```

Replace `COMMIT_SHA` as above and `OLD_SHA` with the commit `stable` points to now (`git ls-remote origin refs/heads/stable`); the push is refused if `stable` moved since, such as by a release. `git ls-remote` must print `COMMIT_SHA`, and the last command must print `["deletion","non_fast_forward","update"]`.

### GitHub host key change

The lane trusts only GitHub's SSH host key pinned as `GITHUB_HOST_KEY` in `plugins/launchpad/scripts/plugin-release-lane.py`. If GitHub rotates that key, the key check refuses before any write. Compare the pinned value with GitHub's published key:

```bash
gh api meta --jq '.ssh_keys[]|select(startswith("ssh-ed25519"))'
```

Open a PR that updates `GITHUB_HOST_KEY` to `github.com` followed by that value, with the `no-release` label. Its merge retries the pending release.

## Historical workflow and scaffold boundary

Scaffolded projects choose their own release conventions. The retired `release-notes-check.yml` workflow was specific to LaunchPad and was not needed in those projects.

The v2.x kernel renderer never shipped `release-notes-check.yml` or `docs/maintainers/` to scaffolded projects. The legacy `init-project.sh` flow previously removed them at init time; v2.1 BL-247 retired that flow. These are historical details, not steps in the current release lane.
