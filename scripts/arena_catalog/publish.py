"""Open or update the Arena catalog pull request. Never pushes main.

The branch is ``arena-catalog/refresh``. An open pull request is updated in
place. A closed branch with no open pull request is replaced with
``--force-with-lease``. Main is never the push target.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from scripts.arena_catalog.redact import one_line
from scripts.arena_catalog.render_static import check_static_cards
from scripts.arena_catalog.validate import validate_path

BOT_BRANCH = "arena-catalog/refresh"
PUSH_REF = "refs/heads/arena-catalog/refresh"
ALLOWED = ("data/arena/twitch.json", "data/arena/youtube.json", "arena/index.html", "index.html")
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_PLATFORM = {"data/arena/twitch.json": "twitch", "data/arena/youtube.json": "youtube"}


class PublishError(Exception):
    """A refusal or a git/gh failure. The message is safe to print."""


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


def _open_pr(repo: str, root: Path, env: dict[str, str]) -> tuple[int | None, str]:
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
    for row in rows:
        if not isinstance(row, dict) or row.get("headRefName") != BOT_BRANCH:
            continue
        number = row.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise PublishError("Unexpected pull request number")
        url = row.get("url") if isinstance(row.get("url"), str) else ""
        return number, url
    return None, ""


def _assert_push_allowed(root: Path, env: dict[str, str]) -> None:
    if BOT_BRANCH in ("main", "master") or PUSH_REF in ("refs/heads/main", "refs/heads/master"):
        raise PublishError("Refusing to push main")
    head = _git(["rev-parse", "--abbrev-ref", "HEAD"], root, env).strip()
    if head != BOT_BRANCH:
        raise PublishError("Refusing to push from the current branch")


def _push(root: Path, env: dict[str, str], *, force_from: str | None) -> None:
    _assert_push_allowed(root, env)
    if force_from:
        if not re.fullmatch(r"[0-9a-f]{40}", force_from):
            raise PublishError("Refusing to force-push without a fetched commit")
        _git(
            [
                "push",
                f"--force-with-lease={PUSH_REF}:{force_from}",
                "origin",
                f"HEAD:{PUSH_REF}",
            ],
            root,
            env,
        )
        return
    _git(["push", "origin", f"HEAD:{PUSH_REF}"], root, env)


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


def _create_pr(result_dir: Path, repo: str, root: Path, env: dict[str, str]) -> str:
    title = (result_dir / "pr-title.txt").read_text(encoding="utf-8").strip()
    body = result_dir / "pr-body.md"
    if title != "Refresh Arena video catalog" or not body.is_file():
        raise PublishError("Pull request text is missing")
    if BOT_BRANCH == "main":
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
            BOT_BRANCH,
            "--title",
            title,
            "--body-file",
            str(body),
        ],
        root,
        env,
    ).strip()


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
    branch_exists = _git_ok(["fetch", "origin", BOT_BRANCH], root, values)
    number, url = _open_pr(repo, root, values)
    if number is not None and not branch_exists:
        raise PublishError("An open pull request exists but its branch could not be fetched")
    if number is not None:
        _git(["checkout", "-B", BOT_BRANCH, f"origin/{BOT_BRANCH}"], root, values)
        try:
            _git(
                ["merge", "origin/main", "--no-edit", "-m", "Merge main into arena catalog refresh"],
                root,
                values,
            )
        except PublishError:
            _git_ok(["merge", "--abort"], root, values)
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
                values,
            )
        leased: str | None = None
    else:
        leased = None
        if branch_exists:
            leased = _git(["rev-parse", f"origin/{BOT_BRANCH}"], root, values).strip()
        _git(["checkout", "-B", BOT_BRANCH, "origin/main"], root, values)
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
    _push(root, values, force_from=leased)
    if number is not None:
        _edit_pr(number, result_dir, repo, root, values)
        print(f"Updated {url}")
        return "updated"
    created = _create_pr(result_dir, repo, root, values)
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
