"""Resolve, check and complete LaunchPad releases from CI."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

MANIFESTS = (
    "plugins/launchpad/.claude-plugin/plugin.json",
    "plugins/launchpad/.codex-plugin/plugin.json",
)
LINTERS = (
    (
        "plugins/launchpad/scripts/plugin-v2-handshake-lint.py",
        "--check-version-coherence",
        "--phase=post-tag",
    ),
    ("plugins/launchpad/scripts/plugin-v2-handshake-lint.py", "--check-leakage"),
    ("plugins/launchpad/scripts/plugin-v2-handshake-lint.py", "--check-freshness"),
    ("plugins/launchpad/scripts/plugin-freshness-check.py", "--gating"),
)
SHIPPED_PREFIX = "plugins/launchpad/"
SHIPPED_EXCLUDE = (
    "plugins/launchpad/scripts/tests/",
    "plugins/launchpad/scripts/plugin_stack_adapters/tests/",
)
NO_RELEASE_LABEL = "no-release"
SEMVER = re.compile(
    r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", re.ASCII
)
SHA = re.compile(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})")
NOTES_DIR = "docs/releases"
NOTE_LINK = re.compile(r"\]\(([^)\s]*)")
URL_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
STABLE_KEY_ENV = "STABLE_DEPLOY_KEY"
# GitHub's published SSH host key (gh api meta); the stable push trusts only it.
GITHUB_HOST_KEY = "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"


class Refusal(Exception):
    """A release precondition or external operation failed."""


def execute(
    argv: list[str],
    root: Path | None = None,
    timeout: int = 120,
    *,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            argv,
            cwd=root,
            env=env,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refusal(
            f"{shlex.join(argv)} could not complete. Repair the tool or connection and retry."
        ) from exc


def command(
    argv: list[str], root: Path | None = None, *, env: dict[str, str] | None = None
) -> str:
    result = execute(argv, root, env=env)
    if result.returncode:
        # Do not echo subprocess diagnostics: authentication errors can contain
        # credentials, and public workflow logs must not expose them. The command
        # line is echoed, so argv must never carry a secret or a notes body.
        raise Refusal(
            f"{shlex.join(argv)} failed. Repair access or repository state and retry."
        )
    return result.stdout.strip()


def git(root: Path, *args: str, env: dict[str, str] | None = None) -> str:
    return command(["git", *args], root, env=env)


@contextlib.contextmanager
def stable_remote(key: str, repository: str) -> Iterator[tuple[str, dict[str, str]]]:
    """Yield the SSH URL and environment that push stable with the deploy key.

    The key and known hosts files exist only inside the block.
    """
    with tempfile.TemporaryDirectory(prefix="stable-key-") as directory:
        key_file = Path(directory) / "key"
        descriptor = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            # OpenSSH needs LF line endings and the final newline that
            # gh secret set strips.
            handle.write("\n".join(key.strip().splitlines()) + "\n")
        hosts_file = Path(directory) / "known_hosts"
        hosts_file.write_text(GITHUB_HOST_KEY + "\n", encoding="utf-8")
        ssh = [
            "ssh",
            "-F",
            "/dev/null",
            "-i",
            str(key_file),
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "IdentityAgent=none",
            "-o",
            f"UserKnownHostsFile={hosts_file}",
            "-o",
            "GlobalKnownHostsFile=/dev/null",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=20",
        ]
        yield (
            f"ssh://git@github.com/{repository}.git",
            {**os.environ, "GIT_SSH_COMMAND": shlex.join(ssh)},
        )


def version_from_json(text: str) -> str:
    value = json.loads(text)
    if not isinstance(value, dict) or not isinstance(value.get("version"), str):
        raise ValueError("manifest has no version string")
    return value["version"]


def working_versions(root: Path) -> tuple[list[str | None], list[str]]:
    versions: list[str | None] = []
    errors = []
    for path in MANIFESTS:
        try:
            versions.append(
                version_from_json((root / path).read_text(encoding="utf-8"))
            )
        except (OSError, ValueError):
            versions.append(None)
            errors.append(f"Manifest {path} is unreadable. Restore its version string.")
    return versions, errors


def current_version(root: Path) -> str:
    versions, errors = working_versions(root)
    version = versions[0]
    if errors or version is None or not SEMVER.fullmatch(version):
        raise Refusal("Version must be plain semver. Repair both plugin manifests.")
    return version


def error(message: str) -> None:
    escaped = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::error::{escaped}", file=sys.stderr)


def note_link(target: str) -> tuple[str, str] | None:
    """Resolve a relative release notes link to its repository path and fragment."""
    if not target or URL_SCHEME.match(target) or target.startswith(("#", "/")):
        return None
    path = target.partition("#")[0]
    resolved = posixpath.normpath(f"{NOTES_DIR}/{path}")
    if resolved == ".." or resolved.startswith("../"):
        raise ValueError(
            f"Release notes link {target} leaves the repository. Fix the link."
        )
    return resolved, target[len(path) :]


def image_ends(text: str) -> set[int]:
    """Return the index of each ']' that closes an image's '![' text, in one pass."""
    opened: list[int] = []
    ends = set()
    for index, char in enumerate(text):
        if char == "[":
            opened.append(index)
        elif char == "]" and opened:
            start = opened.pop()
            if start and text[start - 1] == "!":
                ends.add(index)
    return ends


def release_body(text: str, repository: str, tag: str) -> str:
    """Pin relative links in release notes to the release tag."""
    images = image_ends(text)

    def rewrite(match: re.Match[str]) -> str:
        link = note_link(match[1])
        if link is None:
            return match[0]
        path, suffix = link
        kind = "raw" if match.start() in images else "blob"
        return f"](https://github.com/{repository}/{kind}/{tag}/{path}{suffix}"

    return NOTE_LINK.sub(rewrite, text)


def note_link_errors(root: Path, text: str) -> list[str]:
    errors = []
    try:
        for match in NOTE_LINK.finditer(text):
            link = note_link(match[1])
            if link is None:
                continue
            try:
                present = (root / link[0]).exists()
            except OSError:
                present = False
            if not present:
                errors.append(
                    f"Release notes link {match[1]} is not in the repository. Fix the link."
                )
    except ValueError as exc:
        errors.append(str(exc))
    return errors


def higher_tag(version: str, tags: list[str]) -> str | None:
    numbers = tuple(map(int, version.split(".")))
    higher = [
        tag
        for tag in tags
        if tag.startswith("v")
        and SEMVER.fullmatch(tag[1:])
        and tuple(map(int, tag[1:].split("."))) > numbers
    ]
    return max(
        higher, key=lambda tag: tuple(map(int, tag[1:].split("."))), default=None
    )


def version_ceiling_message(version: str, highest: str) -> str:
    return (
        f"v{version} is below {highest}. Bump above it; if that release already "
        "contains this commit, this version is skipped and nothing is lost."
    )


def checks(root: Path) -> int:
    versions, errors = working_versions(root)
    version = versions[0]
    plain = version is not None and SEMVER.fullmatch(version) is not None
    if not plain:
        errors.append("Version must be plain semver. Use MAJOR.MINOR.PATCH.")
    if versions[0] != versions[1]:
        errors.append(
            "Plugin manifest versions differ. Set both manifests to one version."
        )
    # Invalid versions still receive the other diagnostics, without allowing a
    # manifest value to escape the release notes directory.
    if version is not None and re.fullmatch(r"[\w.+-]+", version, re.ASCII):
        notes = root / NOTES_DIR / f"v{version}.md"
        try:
            text = notes.read_text(encoding="utf-8")
            if not re.search(r"^# ", text, re.MULTILINE):
                errors.append(
                    "Release notes need a '# ' heading. Add the release heading."
                )
            errors.extend(note_link_errors(root, text))
        except OSError:
            errors.append(
                f"Release notes docs/releases/v{version}.md are missing. Add them."
            )
        except UnicodeError:
            errors.append(
                f"Release notes docs/releases/v{version}.md are unreadable. Restore them and retry."
            )
    else:
        errors.append(
            "Release notes cannot be resolved. Repair the version and add notes."
        )
    tags = git(root, "tag", "--list").splitlines()
    if plain and f"v{version}" not in tags:
        assert version is not None
        highest = higher_tag(version, tags)
        if highest:
            errors.append(version_ceiling_message(version, highest))
    if errors:
        for message in errors:
            error(message)
        return 1
    for args in LINTERS:
        result = execute([sys.executable, *args], root, timeout=600)
        if result.stdout:
            print(result.stdout, end="")
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        if result.returncode:
            raise Refusal(f"Release check {args[1]} failed. Fix that check and retry.")
    return 0


@dataclass(frozen=True)
class RemoteState:
    tag: str | None
    main: str
    stable: str | None
    release: str


def remote_state(root: Path, tag: str) -> RemoteState:
    tag_ref = f"refs/tags/{tag}"
    main_ref = "refs/heads/main"
    stable_ref = "refs/heads/stable"
    output = git(
        root, "ls-remote", "origin", tag_ref, f"{tag_ref}^{{}}", main_ref, stable_ref
    )
    refs = {}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) != 2 or not SHA.fullmatch(fields[0]):
            raise Refusal("Remote refs are unreadable. Repair origin and retry.")
        refs[fields[1]] = fields[0]
    if main_ref not in refs:
        raise Refusal("origin/main is missing. Restore main before releasing.")
    fetch = ["fetch", "--no-tags", "origin", f"{main_ref}:refs/remotes/origin/main"]
    if stable_ref in refs:
        fetch.append(f"{stable_ref}:refs/remotes/origin/stable")
    if tag_ref in refs:
        fetch.append(f"{tag_ref}:{tag_ref}")
    git(root, *fetch)
    releases_text = command(
        [
            "gh",
            "api",
            "repos/{owner}/{repo}/releases?per_page=100",
            "--paginate",
            "--slurp",
        ],
        root,
    )
    try:
        pages = json.loads(releases_text)
        if (
            not isinstance(pages, list)
            or not pages
            or any(not isinstance(page, list) for page in pages)
        ):
            raise ValueError("invalid release pages")
        releases = [entry for page in pages for entry in page]
        if any(
            not isinstance(entry, dict)
            or not isinstance(entry.get("tag_name"), str)
            or not isinstance(entry.get("draft"), bool)
            for entry in releases
        ):
            raise ValueError("invalid release listing")
    except ValueError as exc:
        raise Refusal(
            "Release list is unreadable. Repair GitHub access and retry."
        ) from exc
    release = "absent"
    for entry in releases:
        if entry["tag_name"] == tag:
            release = "draft" if entry["draft"] else "published"
            break
    return RemoteState(
        refs.get(f"{tag_ref}^{{}}", refs.get(tag_ref)),
        refs[main_ref],
        refs.get(stable_ref),
        release,
    )


def ancestor(root: Path, older: str, newer: str) -> bool:
    result = execute(["git", "merge-base", "--is-ancestor", older, newer], root)
    if result.returncode not in (0, 1):
        raise Refusal("Git ancestry check failed. Fetch full history and retry.")
    return result.returncode == 0


def release_sha(root: Path, value: str | None) -> str:
    if value is None or not SHA.fullmatch(value):
        raise Refusal(
            "Release SHA is missing or invalid. Set the full commit SHA and retry."
        )
    return git(root, "rev-parse", "--verify", f"{value}^{{commit}}")


def validate_commit(root: Path, sha: str, version: str, state: RemoteState) -> None:
    if not ancestor(root, sha, state.main):
        raise Refusal(
            "Release commit is not on origin/main. Merge it to main before releasing."
        )
    if state.tag is None:
        try:
            main_version = version_from_json(
                git(root, "show", f"refs/remotes/origin/main:{MANIFESTS[0]}")
            )
            if not SEMVER.fullmatch(main_version):
                raise ValueError("invalid main version")
        except (Refusal, ValueError) as exc:
            raise Refusal(
                "origin/main manifest is unreadable or not plain semver. "
                "Restore a valid version on main before retrying."
            ) from exc
        if tuple(map(int, main_version.split("."))) < tuple(
            map(int, version.split("."))
        ):
            raise Refusal(
                f"v{version} was rolled back on main to v{main_version}; "
                "it will not be released. Close its failure issue by hand."
            )
    else:
        if not ancestor(root, state.tag, state.main):
            raise Refusal(
                "Release tag is off main. The maintainer must repair the tag."
            )
        for path in MANIFESTS:
            text = git(root, "show", f"{state.tag}:{path}")
            try:
                matches = version_from_json(text) == version
            except ValueError:
                matches = False
            if not matches:
                raise Refusal(
                    f"Release tag manifest {path} holds another version. "
                    "The maintainer must repair the tag; it will not be moved."
                )


def plan_output(text: str) -> None:
    destination = os.environ.get("GITHUB_OUTPUT")
    if destination:
        with Path(destination).open("a", encoding="utf-8") as handle:
            handle.write(text)
    else:
        print(text, end="")


def plan(root: Path) -> int:
    version = current_version(root)
    tag = f"v{version}"
    # The failure report titles its issue from these, even when plan refuses.
    plan_output(f"version={version}\ntag={tag}\n")
    state = remote_state(root, tag)
    done = (
        state.tag is not None
        and state.release == "published"
        and state.stable is not None
        and ancestor(root, state.tag, state.stable)
    )
    sha = (
        state.tag
        if state.tag is not None
        else release_sha(root, os.environ.get("GITHUB_SHA"))
    )
    validate_commit(root, sha, version, state)
    plan_output(f"sha={sha}\ndone={str(done).lower()}\n")
    return 0


def require_live_tag(root: Path, tag: str, sha: str) -> None:
    tag_ref = f"refs/tags/{tag}"
    peeled_ref = f"{tag_ref}^{{}}"
    refs = {}
    for line in git(root, "ls-remote", "origin", tag_ref, peeled_ref).splitlines():
        fields = line.split()
        if (
            len(fields) != 2
            or not SHA.fullmatch(fields[0])
            or fields[1] not in (tag_ref, peeled_ref)
        ):
            raise Refusal(
                f"Release tag {tag} is unreadable. Repair the tag before retrying."
            )
        refs[fields[1]] = fields[0]
    commit = refs.get(peeled_ref, refs.get(tag_ref))
    if commit != sha:
        raise Refusal(
            f"Release tag {tag} points to {commit or 'missing'}, expected release commit {sha}. "
            "Repair the tag before retrying; it will not be moved."
        )


def publish(root: Path, key: str) -> int:
    version = current_version(root)
    tag = f"v{version}"
    sha = release_sha(root, os.environ.get("RELEASE_SHA"))
    if git(root, "rev-parse", "HEAD") != sha:
        raise Refusal(
            "HEAD is not RELEASE_SHA. Check out the release commit before publishing."
        )
    state = remote_state(root, tag)
    validate_commit(root, sha, version, state)
    if state.tag is not None and state.tag != sha:
        raise Refusal(
            "Release tag differs from RELEASE_SHA. Use the tagged commit; never move it."
        )
    if state.release == "draft":
        raise Refusal(
            "A draft release exists. The maintainer must publish or delete the draft."
        )
    move_stable = state.stable is None
    if state.stable is not None and state.stable != sha:
        if ancestor(root, state.stable, sha):
            move_stable = True
        elif not ancestor(root, sha, state.stable):
            raise Refusal(
                "stable has diverged. The maintainer must repair stable before retrying."
            )
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    if (state.release == "absent" or move_stable) and not repository:
        raise Refusal(
            "GITHUB_REPOSITORY is not set. Run publish from the release workflow."
        )
    body = None
    if state.release == "absent":
        try:
            notes = (root / NOTES_DIR / f"{tag}.md").read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise Refusal(
                f"Release notes {NOTES_DIR}/{tag}.md are unreadable. Restore them and retry."
            ) from exc
        try:
            body = release_body(notes, repository, tag)
        except ValueError as exc:
            raise Refusal(str(exc)) from exc
    if state.tag is None:
        live_tags = []
        for line in git(root, "ls-remote", "--tags", "origin").splitlines():
            fields = line.split()
            if len(fields) != 2 or not SHA.fullmatch(fields[0]):
                raise Refusal("Remote tags are unreadable. Repair origin and retry.")
            if fields[1].startswith("refs/tags/"):
                live_tags.append(fields[1].removeprefix("refs/tags/"))
        highest = higher_tag(version, live_tags)
        if tag not in live_tags and highest:
            raise Refusal(version_ceiling_message(version, highest))
    if move_stable:
        if not key.strip():
            raise Refusal(
                f"{STABLE_KEY_ENV} is not set. Run publish from the release workflow "
                "on main; the release environment supplies it."
            )
        # A dry run authenticates with the key and opens the write service but
        # sends nothing, so an unusable, read-only or deleted key or a changed
        # host key stops the release before the tag exists. Rulesets are
        # evaluated only on a real update: a ruleset refusal surfaces at the
        # stable push, after the tag and release, and a dispatch resumes it.
        with stable_remote(key, repository) as (url, env):
            try:
                git(root, "push", "--dry-run", url, f"{sha}:refs/heads/stable", env=env)
            except Refusal as exc:
                raise Refusal(
                    f"The {STABLE_KEY_ENV} check failed; nothing was written. If GitHub "
                    "was unreachable, rerun. Otherwise confirm the key is this "
                    "repository's write deploy key, the organization "
                    "allows deploy keys, and GITHUB_HOST_KEY matches gh api meta "
                    "(Stable lock in docs/maintainers/RELEASE_PROCESS.md)."
                ) from exc
    if state.tag is None:
        # All state rows and the stable key have been validated before the first write.
        git(root, "tag", "-a", tag, "-m", f"LaunchPad {tag}", sha)
        git(root, "push", "origin", f"refs/tags/{tag}")
    if body is not None:
        with tempfile.TemporaryDirectory(prefix="release-notes-") as directory:
            # A file keeps the body out of failure messages, which echo the command.
            notes_file = Path(directory) / f"{tag}.md"
            notes_file.write_text(body, encoding="utf-8")
            for attempt in range(3):
                require_live_tag(root, tag, sha)
                try:
                    command(
                        [
                            "gh",
                            "release",
                            "create",
                            tag,
                            "--verify-tag",
                            "--title",
                            f"LaunchPad {tag}",
                            "--notes-file",
                            str(notes_file),
                        ],
                        root,
                    )
                    break
                except Refusal:
                    if attempt == 2:
                        raise
                    time.sleep(10)
    if move_stable:
        require_live_tag(root, tag, sha)
        with stable_remote(key, repository) as (url, env):
            git(root, "push", url, f"{sha}:refs/heads/stable", env=env)
    print(f"Release {tag} is published and stable contains {sha}.")
    return 0


def pr_guard(root: Path) -> int:
    versions, errors = working_versions(root)
    if errors or versions[0] != versions[1]:
        raise Refusal(
            "Plugin manifest versions differ or are unreadable. Repair both manifests."
        )
    base = os.environ.get("LP_BASE_REF", "origin/main")
    try:
        previous = version_from_json(git(root, "show", f"{base}:{MANIFESTS[0]}"))
    except ValueError as exc:
        raise Refusal(
            "Base manifest is unreadable. Restore its version and retry."
        ) from exc
    existing_version = False
    if versions[0] != previous:
        print("Version changed: running all release checks.")
        result = checks(root)
        if result:
            return result
        existing_version = f"v{versions[0]}" in git(root, "tag", "--list").splitlines()
        if not existing_version:
            return 0
    changed = git(
        root, "diff", "--no-renames", "--name-only", "-z", f"{base}...HEAD"
    ).split("\0")
    shipped = [
        path
        for path in changed
        if path.startswith(SHIPPED_PREFIX)
        and not path.startswith(SHIPPED_EXCLUDE)
        and not (existing_version and path in MANIFESTS)
    ]
    try:
        labels = json.loads(os.environ.get("PR_LABELS", "[]"))
    except ValueError:
        labels = []
    if not isinstance(labels, list) or not all(
        isinstance(label, str) for label in labels
    ):
        labels = []
    if shipped and NO_RELEASE_LABEL not in labels:
        raise Refusal(
            "Shipped files changed: "
            + ", ".join(shipped)
            + ". Bump the version, or add no-release when this change should ride with the next release."
        )
    print(
        "no-release label defers shipped changes."
        if shipped
        else "No shipped files changed."
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("checks", "plan", "publish", "pr-guard"))
    # The deploy key leaves the environment before any child process starts and
    # reaches only publish, so no other command or tool ever receives it.
    key = os.environ.pop(STABLE_KEY_ENV, "")
    args = parser.parse_args()
    try:
        root = Path(command(["git", "rev-parse", "--show-toplevel"]))
        if args.command == "publish":
            return publish(root, key)
        return {
            "checks": checks,
            "plan": plan,
            "pr-guard": pr_guard,
        }[args.command](root)
    except Refusal as exc:
        error(str(exc))
        return 1
    except (OSError, UnicodeError) as exc:
        error(
            f"Repository file operation failed ({type(exc).__name__}). Repair files and retry."
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
