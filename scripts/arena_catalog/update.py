"""Write Twitch and YouTube Arena catalogs. Skips a platform instead of failing the run.

Missing credentials, HTTP failures, and invalid responses leave that platform's
file untouched. The process still exits 0. Secret values are not printed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from scripts.arena_catalog.fetch import (
    FetchError,
    JsonHttp,
    clean_secret,
    fetch_twitch_items,
    fetch_youtube_items,
    safe_error,
    same_catalog,
    twitch_document,
    youtube_document,
)
from scripts.arena_catalog.redact import one_line
from scripts.arena_catalog.validate import load_json, validate_document

TWITCH_REL = "data/arena/twitch.json"
YOUTUBE_REL = "data/arena/youtube.json"
TITLE = "Refresh Arena video catalog"


def _write_json(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def _existing_count(path: Path) -> int | None:
    document, errors = load_json(path)
    if errors or not isinstance(document, dict) or not isinstance(document.get("items"), list):
        return None
    return len(document["items"])


def _result(status: str, count: int | None, notice: str) -> dict:
    return {"status": status, "count": count, "notice": notice}


def _skip(notice: str, path: Path, secrets: list[str]) -> dict:
    safe = one_line(notice, secrets=secrets)
    print(f"::notice::{safe}")
    return _result("skipped", _existing_count(path), safe)


def update_twitch(path: Path, *, now: datetime, http: JsonHttp, env: dict[str, str]) -> dict:
    client_id = clean_secret(env.get("TWITCH_CLIENT_ID"))
    client_secret = clean_secret(env.get("TWITCH_CLIENT_SECRET"))
    secrets = [value for value in (client_id, client_secret) if value]
    if client_id is None or client_secret is None:
        return _skip("twitch skipped: missing TWITCH_CLIENT_ID or TWITCH_CLIENT_SECRET", path, secrets)
    try:
        items = fetch_twitch_items(client_id, client_secret, http)
        document = twitch_document(items, now)
        problems = validate_document(document, "twitch", TWITCH_REL)
        if problems:
            return _skip("twitch skipped: fetched catalog failed validation", path, secrets)
        existing, _errors = load_json(path)
        if same_catalog(existing, document):
            count = len(document["items"])
            print(f"twitch unchanged ({count})")
            return _result("unchanged", count, "")
        _write_json(path, document)
        count = len(document["items"])
        print(f"twitch updated ({count})")
        return _result("updated", count, "")
    except FetchError as exc:
        return _skip(f"twitch skipped: {safe_error(exc, secrets)}", path, secrets)
    except Exception:
        return _skip("twitch skipped: request failed", path, secrets)


def update_youtube(path: Path, *, now: datetime, http: JsonHttp, env: dict[str, str]) -> dict:
    api_key = clean_secret(env.get("YOUTUBE_API_KEY"))
    secrets = [api_key] if api_key else []
    if api_key is None:
        return _skip("youtube skipped: missing YOUTUBE_API_KEY", path, secrets)
    try:
        items = fetch_youtube_items(api_key, http)
        document = youtube_document(items, now)
        problems = validate_document(document, "youtube", YOUTUBE_REL)
        if problems:
            return _skip("youtube skipped: fetched catalog failed validation", path, secrets)
        existing, _errors = load_json(path)
        if same_catalog(existing, document):
            count = len(document["items"])
            print(f"youtube unchanged ({count})")
            return _result("unchanged", count, "")
        _write_json(path, document)
        count = len(document["items"])
        print(f"youtube updated ({count})")
        return _result("updated", count, "")
    except FetchError as exc:
        return _skip(f"youtube skipped: {safe_error(exc, secrets)}", path, secrets)
    except Exception:
        return _skip("youtube skipped: request failed", path, secrets)


def render_summary(platforms: dict[str, dict]) -> str:
    lines = ["## Arena catalog", ""]
    for name in ("twitch", "youtube"):
        row = platforms[name]
        count = "unchanged file" if row["count"] is None else str(row["count"])
        lines.append(f"- {name}: {row['status']} ({count})")
        if row["notice"]:
            lines.append(f"  - {row['notice']}")
    lines.append("- rumble: manual file, not fetched")
    lines.append("")
    return "\n".join(lines)


def render_pr_body(platforms: dict[str, dict]) -> str:
    def cell(name: str) -> tuple[str, str]:
        row = platforms[name]
        if row["status"] == "skipped":
            detail = row["notice"] or "skipped"
            return "skipped, file left unchanged", detail
        if row["status"] == "unchanged":
            return "unchanged", f"{row['count']} videos"
        return "updated", f"{row['count']} videos"

    twitch_state, twitch_detail = cell("twitch")
    youtube_state, youtube_detail = cell("youtube")
    lines = [
        "## Arena catalog refresh",
        "",
        "Updates the Arena Twitch and YouTube lists from the official APIs.",
        "This pull request does not merge itself and does not change Rumble.",
        "",
        "| Platform | Result | Detail |",
        "| --- | --- | --- |",
        "| Rumble | Manual | `data/arena-vods.json` is not fetched |",
        f"| Twitch | {twitch_state} | {twitch_detail} |",
        f"| YouTube | {youtube_state} | {youtube_detail} |",
        "",
        "Twitch is every video Helix currently returns (`type=all`: archive, highlight, and upload). Expired broadcasts drop off on the next successful run.",
        "YouTube is the public uploads playlist, without videos that are upcoming or live now. Shorts and completed live replays are marked.",
        "",
        "Repository secrets, by name: `TWITCH_CLIENT_ID`, `TWITCH_CLIENT_SECRET`, and `YOUTUBE_API_KEY`. This pull request does not contain secret values.",
        "",
    ]
    return "\n".join(lines)


def update_catalogs(
    root: Path,
    *,
    now: datetime | None = None,
    http: JsonHttp | None = None,
    env: dict[str, str] | None = None,
) -> dict:
    moment = now or datetime.now(timezone.utc)
    client = http or JsonHttp()
    values = env if env is not None else dict(os.environ)
    twitch_path = root / TWITCH_REL
    youtube_path = root / YOUTUBE_REL
    platforms = {
        "twitch": update_twitch(twitch_path, now=moment, http=client, env=values),
        "youtube": update_youtube(youtube_path, now=moment, http=client, env=values),
    }
    changed = [
        rel
        for rel, name in ((TWITCH_REL, "twitch"), (YOUTUBE_REL, "youtube"))
        if platforms[name]["status"] == "updated"
    ]
    return {"platforms": platforms, "changed": changed}


def write_result(result_dir: Path, payload: dict) -> None:
    result_dir.mkdir(parents=True, exist_ok=True)
    (result_dir / "result.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (result_dir / "changed.txt").write_text(
        "".join(path + "\n" for path in payload["changed"]),
        encoding="utf-8",
    )
    summary = render_summary(payload["platforms"])
    (result_dir / "summary.md").write_text(summary, encoding="utf-8")
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as handle:
            handle.write(summary)
    if payload["changed"]:
        (result_dir / "pr-title.txt").write_text(TITLE + "\n", encoding="utf-8")
        (result_dir / "pr-body.md").write_text(render_pr_body(payload["platforms"]), encoding="utf-8")
        (result_dir / "commit-message.txt").write_text(TITLE + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Refresh Arena Twitch and YouTube catalogs.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--result-dir", required=True)
    args = parser.parse_args(argv)
    payload = update_catalogs(Path(args.root))
    write_result(Path(args.result_dir), payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
