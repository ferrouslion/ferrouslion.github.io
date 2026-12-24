"""Open or update the Arena catalog pull request. Never pushes main.

Each refresh without an open pull request uses a fresh branch under
``arena-catalog/refresh-...`` and a normal push. An open Arena catalog
refresh pull request is updated on its existing branch with a fast-forward
push, merging ``origin/main`` when needed. Pushes are never forced.
Main is never the push target.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from scripts.arena_catalog.redact import one_line
from scripts.arena_catalog.render_static import check_static_cards
from scripts.arena_catalog.validate import validate_path

BRANCH_PREFIX = "arena-catalog/refresh"
ALLOWED = ("data/arena/twitch.json", "data/arena/youtube.json", "arena/index.html", "index.html")
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_REFRESH_HEAD = re.compile(r"^arena-catalog/refresh(?:-[A-Za-z0-9._-]+)?$")
_PLATFORM = {"data/arena/twitch.json": "twitch", "data/arena/youtube.json": "youtube"}
_PROTECTED = ("main", "master")


class PublishError(Exception):
    """A refusal or a git/gh failure. The message is safe to print."""


def is_refresh_branch(name: object) -> bool:
    """True for the leftover refresh branch and unique ``refresh-...`` names."""
    return isinstance(name, str) and _REFRESH_HEAD.fullmatch(name) is not None


def fresh_branch_name(*, now: datetime | None = None, run_id: str | None = None) -> str:
    """Return a unique refresh branch name for a new pull request."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    suffix = run_id if run_id is not None else os.environ.get("GITHUB_RUN_ID", "")
    if re.fullmatch(r"[0-9]+", suffix or ""):
        return f"{BRANCH_PREFIX}-{stamp}-{suffix}"
    return f"{BRANCH_PREFIX}-{stamp}"


def _env() -> dict[str, str]:
    values = os.environ.copy()
    for key in ("TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "YOUTUBE_API_KEY"):
        values.pop(key, None)
    values["GIT_TERMINAL_PROMPT"] = "0"
    return values


def _run(cmd: list[str], root: Path, env: dict[str, str]) -> str:
    result = subprocess.run(
        cmd,
        cwd=root,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        detail = one_line(result.stderr or result.stdout or "command failed")
        raise PublishError(f"{cmd[0]} {cmd[1] if len(cmd) > 1 else ''} failed: {detail}".strip())
    return result.stdout


def _git(args: list[str], root: Path, env: dict[str, str]) -> str:
    return _run(["git", *args], root, env)


def _git_ok(args: list[str], root: Path, env: dict[str, str]) -> bool:
    try:
        _git(args, root, env)
    except PublishError:
        return False
    return True


def _gh(args: list[str], root: Path, env: dict[str, str]) -> str:
    return _run(["gh", *args], root, env)


def _changed(result_dir: Path) -> list[str]:
    listing = result_dir / "changed.txt"
    if not listing.is_file():
        return []
    paths = []
    for line in listing.read_text(encoding="utf-8").splitlines():
        rel = line.strip()
        if not rel:
            continue
        if rel not in ALLOWED:
            raise PublishError("Refusing unexpected path")
        paths.append(rel)
    return paths


def _resolve(root: Path, rel: str) -> Path:
    if rel not in ALLOWED:
        raise PublishError("Refusing unexpected path")
    path = (root / rel).resolve()
    root_resolved = root.resolve()
    if path != root_resolved and root_resolved not in path.parents:
        raise PublishError("Refusing unexpected path")
    return path


def _read_bytes(root: Path, paths: list[str]) -> dict[str, bytes]:
    blobs = {}
    for rel in paths:
        path = _resolve(root, rel)
        if not path.is_file():
            raise PublishError("Changed catalog file is missing")
        blobs[rel] = path.read_bytes()
    return blobs


def _open_pr(repo: str, root: Path, env: dict[str, str]) -> tuple[int | None, str, str]:
    raw = _gh(
        [
            "pr",
            "list",
            "--repo",
            repo,
            "--base",
            "main",
            "--state",
            "open",
            "--limit",
            "50",
            "--json",
            "number,headRefName,url",
        ],
        root,
        env,
    )
    try:
        rows = json.loads(raw or "[]")
    except json.JSONDecodeError as exc:
        raise PublishError("Could not read open pull requests") from exc
    if not isinstance(rows, list):
        raise PublishError("Could not read open pull requests")
    matches: list[tuple[int, str, str]] = []
    for row in rows:
        if not isinstance(row, dict) or not is_refresh_branch(row.get("headRefName")):
            continue
        number = row.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise PublishError("Unexpected pull request number")
        url = row.get("url") if isinstance(row.get("url"), str) else ""
        head = row.get("headRefName")
        assert isinstance(head, str)
        matches.append((number, url, head))
    if len(matches) > 1:
        raise PublishError("More than one open Arena catalog refresh pull request")
    if not matches:
        return None, "", ""
    return matches[0]


def _assert_branch_allowed(branch: str) -> None:
    if branch in _PROTECTED or f"refs/heads/{branch}" in {f"refs/heads/{name}" for name in _PROTECTED}:
        raise PublishError("Refusing to push main")
    if not is_refresh_branch(branch):
        raise PublishError("Refusing unexpected branch name")


def _assert_push_allowed(root: Path, env: dict[str, str], branch: str) -> None:
    _assert_branch_allowed(branch)
    head = _git(["rev-parse", "--abbrev-ref", "HEAD"], root, env).strip()
    if head in _PROTECTED:
        raise PublishError("Refusing to push main")
    if head != branch:
        raise PublishError("Refusing to push from the current branch")


def _push(root: Path, env: dict[str, str], branch: str) -> None:
    _assert_push_allowed(root, env, branch)
    push_ref = f"refs/heads/{branch}"
    if push_ref in ("refs/heads/main", "refs/heads/master"):
        raise PublishError("Refusing to push main")
    _git(["push", "origin", f"HEAD:{push_ref}"], root, env)


def _edit_pr(number: int, result_dir: Path, repo: str, root: Path, env: dict[str, str]) -> None:
    title = (result_dir / "pr-title.txt").read_text(encoding="utf-8").strip()
    body = result_dir / "pr-body.md"
    if title != "Refresh Arena video catalog" or not body.is_file():
        raise PublishError("Pull request text is missing")
    _gh(
        ["pr", "edit", str(number), "--repo", repo, "--title", title, "--body-file", str(body)],
        root,
        env,
    )


def _create_pr(branch: str, result_dir: Path, repo: str, root: Path, env: dict[str, str]) -> str:
    title = (result_dir / "pr-title.txt").read_text(encoding="utf-8").strip()
    body = result_dir / "pr-body.md"
    if title != "Refresh Arena video catalog" or not body.is_file():
        raise PublishError("Pull request text is missing")
    _assert_branch_allowed(branch)
    if branch in _PROTECTED:
        raise PublishError("Refusing to open a pull request from main")
    return _gh(
        [
            "pr",
            "create",
            "--repo",
            repo,
            "--base",
            "main",
            "--head",
            branch,
            "--title",
            title,
            "--body-file",
            str(body),
        ],
        root,
        env,
    ).strip()


def _remote_branch_exists(branch: str, root: Path, env: dict[str, str]) -> bool:
    return _git_ok(["ls-remote", "--exit-code", "--heads", "origin", f"refs/heads/{branch}"], root, env)


def _allocate_branch(root: Path, env: dict[str, str]) -> str:
    base = fresh_branch_name(run_id=env.get("GITHUB_RUN_ID", ""))
    name = base
    n = 2
    while _remote_branch_exists(name, root, env):
        name = f"{base}-{n}"
        n += 1
        if n > 20:
            raise PublishError("Could not allocate a fresh refresh branch")
    _assert_branch_allowed(name)
    return name


def _merge_main(root: Path, env: dict[str, str]) -> None:
    try:
        _git(
            ["merge", "origin/main", "--no-edit", "-m", "Merge main into arena catalog refresh"],
            root,
            env,
        )
    except PublishError:
        _git_ok(["merge", "--abort"], root, env)
        _git(
            [
                "merge",
                "origin/main",
                "-X",
                "ours",
                "--no-edit",
                "-m",
                "Merge main into arena catalog refresh",
            ],
            root,
            env,
        )


def publish(root: Path, result_dir: Path, *, repo: str, env: dict[str, str] | None = None) -> str:
    """Return ``idle``, ``created``, ``updated``, or ``uptodate``."""
    if _REPO_RE.fullmatch(repo) is None:
        raise PublishError("Unexpected repository name")
    paths = _changed(result_dir)
    if not paths:
        print("No Arena catalog changes")
        return "idle"
    values = env if env is not None else _env()
    blobs = _read_bytes(root, paths)
    _git_ok(["merge", "--abort"], root, values)
    _git(["reset", "--hard", "HEAD"], root, values)
    _git_ok(["clean", "-fd", "--", "data/arena"], root, values)
    _git_ok(["checkout", "--", "arena/index.html", "index.html"], root, values)
    _git(["fetch", "origin", "main"], root, values)
    number, url, head = _open_pr(repo, root, values)
    if number is not None:
        _assert_branch_allowed(head)
        if not _git_ok(["fetch", "origin", head], root, values):
            raise PublishError("An open pull request exists but its branch could not be fetched")
        branch = head
        _git(["checkout", "-B", branch, f"origin/{branch}"], root, values)
        _merge_main(root, values)
    else:
        branch = _allocate_branch(root, values)
        _git(["checkout", "-B", branch, "origin/main"], root, values)
    for rel, blob in blobs.items():
        destination = _resolve(root, rel)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(blob)
        if rel in _PLATFORM:
            problems = validate_path(destination, _PLATFORM[rel])
            if problems:
                raise PublishError("Refusing to commit a catalog file that failed validation")
    if "arena/index.html" in blobs or "index.html" in blobs:
        problems = check_static_cards(root)
        if problems:
            raise PublishError("Refusing to commit Arena cards that drifted from the catalog")
        from scripts.arena_catalog.render_static import check_homepage_static

        home_problems = check_homepage_static(root)
        if home_problems:
            raise PublishError("Refusing to commit homepage cards that drifted from the catalog")
    _git(["config", "user.name", BOT_NAME], root, values)
    _git(["config", "user.email", BOT_EMAIL], root, values)
    _git(["add", "--", *paths], root, values)
    staged = [line for line in _git(["diff", "--cached", "--name-only"], root, values).splitlines() if line]
    if any(line not in ALLOWED for line in staged):
        raise PublishError("Refusing to commit unexpected files")
    if not staged:
        if number is not None:
            _edit_pr(number, result_dir, repo, root, values)
            print(f"Updated pull request body {url}")
            return "updated"
        print("Catalog branch already matches")
        return "uptodate"
    message = result_dir / "commit-message.txt"
    if not message.is_file():
        raise PublishError("Commit message is missing")
    _git(["commit", "-F", str(message)], root, values)
    _push(root, values, branch)
    if number is not None:
        _edit_pr(number, result_dir, repo, root, values)
        print(f"Updated {url}")
        return "updated"
    created = _create_pr(branch, result_dir, repo, root, values)
    print(f"Opened {created}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and created:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(f"\nPull request: {created}\n")
    return "created"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Open or update the Arena catalog pull request.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--result-dir", required=True)
    args = parser.parse_args(argv)
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    try:
        publish(Path(args.root), Path(args.result_dir), repo=repo)
    except PublishError as exc:
        print(f"::error::{one_line(str(exc))}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
