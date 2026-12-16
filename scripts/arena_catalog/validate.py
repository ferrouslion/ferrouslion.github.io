"""Validate Arena catalog JSON. Nothing in this module opens a socket.

``data/arena-vods.json`` is the hand-maintained Rumble list. ``data/arena/twitch.json``
and ``data/arena/youtube.json`` are the workflow catalogs. URLs are parsed, not fetched.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

MAX_BYTES = 2 * 1024 * 1024
MAX_ITEMS = 2000
MAX_TITLE = 500
MAX_ID = 64
MAX_SOURCE = 300
MAX_DURATION = 7 * 24 * 60 * 60

RUMBLE_CHANNEL = "https://rumble.com/user/ferrouslion"
TWITCH_CHANNEL = "https://www.twitch.tv/ferrouslion"
TWITCH_LOGIN = "ferrouslion"
YOUTUBE_CHANNEL_ID = "UCpGXjtF4LLnHf9ES3fNwSQQ"
YOUTUBE_CHANNEL = "https://www.youtube.com/channel/UCpGXjtF4LLnHf9ES3fNwSQQ"

TWITCH_KINDS = frozenset({"archive", "highlight", "upload"})
YOUTUBE_KINDS = frozenset({"video", "live", "short"})

_TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$",
    re.ASCII,
)
_SCRIPT_CLOSE_RE = re.compile(r"<\s*/\s*script", re.IGNORECASE)
_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$", re.ASCII)
_TWITCH_ID_RE = re.compile(r"^[0-9]{1,20}$", re.ASCII)
_CREDENTIAL_QUERY = ("key=", "access_token=", "client_secret=", "secret=")


def parse_timestamp(value: object) -> datetime | None:
    """UTC instant, or None when the string is not ISO 8601 with a timezone."""
    if not isinstance(value, str) or _TIMESTAMP_RE.fullmatch(value) is None:
        return None
    text = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _pointer(parts: list[object]) -> str:
    if not parts:
        return "/"
    escaped = []
    for part in parts:
        escaped.append(str(part).replace("~", "~0").replace("/", "~1"))
    return "/" + "/".join(escaped)


def _string_problem(value: object, pointer: str, *, max_length: int) -> str | None:
    if not isinstance(value, str):
        return f"{pointer}: must be a string"
    text = value.strip()
    if not text:
        return f"{pointer}: is empty"
    if text != value:
        return f"{pointer}: must not have leading or trailing whitespace"
    if len(text) > max_length:
        return f"{pointer}: is longer than {max_length} characters"
    if any(ord(ch) < 32 for ch in text):
        return f"{pointer}: contains a control character"
    if _SCRIPT_CLOSE_RE.search(text):
        return f"{pointer}: cannot contain a closing script tag"
    return None


def _url_problem(value: object, pointer: str, *, hosts: frozenset[str] | None = None) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return f"{pointer}: must be an https URL"
    parts = urlsplit(value.strip())
    if parts.scheme != "https":
        return f"{pointer}: must use https"
    if parts.username or parts.password:
        return f"{pointer}: must not include credentials"
    host = (parts.hostname or "").lower()
    if not host:
        return f"{pointer}: must include a host"
    if parts.port not in (None, 443):
        return f"{pointer}: must not include a port"
    if hosts is not None and host not in hosts:
        return f"{pointer}: host is not allowed"
    query = parts.query.lower()
    if any(needle in query for needle in _CREDENTIAL_QUERY):
        return f"{pointer}: query must not include credentials"
    return None


def _duration_problem(value: object, pointer: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"{pointer}: durationSeconds must be a number or null"
    if isinstance(value, float) and not math.isfinite(value):
        return f"{pointer}: durationSeconds must be a finite number"
    if value < 0 or value > MAX_DURATION:
        return f"{pointer}: durationSeconds is out of range"
    return None


def _id_problem(value: object, pointer: str, platform: str) -> str | None:
    problem = _string_problem(value, pointer, max_length=MAX_ID)
    if problem:
        return problem
    assert isinstance(value, str)
    if "/" in value or "\\" in value or ".." in value or any(ch.isspace() for ch in value):
        return f"{pointer}: is not a safe id"
    if platform == "twitch" and _TWITCH_ID_RE.fullmatch(value) is None:
        return f"{pointer}: must be a Twitch video id"
    if platform == "youtube" and _YOUTUBE_ID_RE.fullmatch(value) is None:
        return f"{pointer}: must be a YouTube video id"
    return None


def _watch_problem(item_id: str, value: object, pointer: str, platform: str, kind: str) -> str | None:
    if platform == "rumble":
        return _url_problem(value, pointer, hosts=frozenset({"rumble.com"}))
    if platform == "twitch":
        expected = f"https://www.twitch.tv/videos/{item_id}"
        if value != expected:
            return f"{pointer}: must be {expected}"
        return None
    if kind == "short":
        expected = f"https://www.youtube.com/shorts/{item_id}"
    else:
        expected = f"https://www.youtube.com/watch?v={item_id}"
    if value != expected:
        return f"{pointer}: must be {expected}"
    return None


def _item_errors(item: object, index: int, platform: str) -> list[str]:
    pointer = _pointer(["items", index])
    if not isinstance(item, dict):
        return [f"{pointer}: must be an object"]
    errors: list[str] = []
    ident = item.get("id")
    id_problem = _id_problem(ident, pointer + "/id", platform)
    if id_problem:
        errors.append(id_problem)
        ident = ""
    title_problem = _string_problem(item.get("title"), pointer + "/title", max_length=MAX_TITLE)
    if title_problem:
        errors.append(title_problem)
    published = parse_timestamp(item.get("publishedAt"))
    if published is None:
        errors.append(f"{pointer}/publishedAt: must be ISO 8601 with a timezone")
    kind = ""
    if platform == "rumble":
        if "kind" in item and item.get("kind") not in (None, ""):
            kind_problem = _string_problem(item.get("kind"), pointer + "/kind", max_length=32)
            if kind_problem:
                errors.append(kind_problem)
    else:
        allowed = TWITCH_KINDS if platform == "twitch" else YOUTUBE_KINDS
        kind_value = item.get("kind")
        if kind_value not in allowed:
            errors.append(f"{pointer}/kind: must be one of {', '.join(sorted(allowed))}")
        else:
            kind = str(kind_value)
        if "durationSeconds" not in item:
            errors.append(f"{pointer}/durationSeconds: is required")
        if "thumbnailUrl" not in item:
            errors.append(f"{pointer}/thumbnailUrl: is required")
    if isinstance(ident, str) and ident and not id_problem:
        watch_problem = _watch_problem(ident, item.get("watchUrl"), pointer + "/watchUrl", platform, kind)
        if watch_problem:
            errors.append(watch_problem)
    elif "watchUrl" not in item:
        errors.append(f"{pointer}/watchUrl: is required")
    thumb = item.get("thumbnailUrl") if "thumbnailUrl" in item else None
    if platform == "rumble":
        if "thumbnailUrl" in item and thumb not in (None, ""):
            thumb_problem = _url_problem(thumb, pointer + "/thumbnailUrl")
            if thumb_problem:
                errors.append(thumb_problem)
    elif "thumbnailUrl" in item and thumb is not None:
        thumb_problem = _url_problem(thumb, pointer + "/thumbnailUrl")
        if thumb_problem:
            errors.append(thumb_problem)
    if "durationSeconds" in item:
        duration_problem = _duration_problem(item.get("durationSeconds"), pointer + "/durationSeconds")
        if duration_problem:
            errors.append(duration_problem)
    return errors


def _order_problem(items: list[dict]) -> str | None:
    previous: tuple[datetime, str] | None = None
    for index, item in enumerate(items):
        published = parse_timestamp(item.get("publishedAt"))
        ident = item.get("id")
        if published is None or not isinstance(ident, str):
            continue
        current = (published, ident)
        if previous is not None:
            prev_time, prev_id = previous
            if published > prev_time or (published == prev_time and ident < prev_id):
                return (
                    f"/items/{index}: must stay newest first "
                    "(id ascending when publishedAt matches)"
                )
        previous = current
    return None


def validate_document(document: object, platform: str, label: str) -> list[str]:
    """Return human-readable errors. An empty list means the document is valid."""
    if platform not in ("rumble", "twitch", "youtube"):
        return [f"{label}: unknown platform"]
    if not isinstance(document, dict):
        return [f"{label}: must be a JSON object"]
    items = document.get("items")
    if not isinstance(items, list):
        errors = _envelope_errors(document, platform, label)
        errors.append(f"{label}: items must be a list")
        return errors
    if len(items) > MAX_ITEMS:
        errors = _envelope_errors(document, platform, label)
        errors.append(f"{label}: items has more than {MAX_ITEMS} entries")
        return errors
    return _collect(document, platform, label, items)


def _envelope_errors(document: dict, platform: str, label: str) -> list[str]:
    errors: list[str] = []
    if platform == "rumble":
        if document.get("channelUrl") != RUMBLE_CHANNEL:
            errors.append(f"{label}: channelUrl must be {RUMBLE_CHANNEL}")
    elif platform == "twitch":
        if document.get("platform") != "twitch":
            errors.append(f"{label}: platform must be twitch")
        if document.get("login") != TWITCH_LOGIN:
            errors.append(f"{label}: login must be {TWITCH_LOGIN}")
        if document.get("channelUrl") != TWITCH_CHANNEL:
            errors.append(f"{label}: channelUrl must be {TWITCH_CHANNEL}")
    else:
        if document.get("platform") != "youtube":
            errors.append(f"{label}: platform must be youtube")
        if document.get("channelId") != YOUTUBE_CHANNEL_ID:
            errors.append(f"{label}: channelId must be {YOUTUBE_CHANNEL_ID}")
        if document.get("channelUrl") != YOUTUBE_CHANNEL:
            errors.append(f"{label}: channelUrl must be {YOUTUBE_CHANNEL}")
    if platform != "rumble":
        source_problem = _string_problem(document.get("source"), "/source", max_length=MAX_SOURCE)
        if source_problem:
            errors.append(f"{label}: {source_problem}")
    if parse_timestamp(document.get("updatedAt")) is None:
        errors.append(f"{label}: updatedAt must be ISO 8601 with a timezone")
    return errors


def _collect(document: dict, platform: str, label: str, items: list[object]) -> list[str]:
    errors = _envelope_errors(document, platform, label)
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    dict_items: list[dict] = []
    for index, item in enumerate(items):
        for problem in _item_errors(item, index, platform):
            errors.append(f"{label}: {problem}")
        if isinstance(item, dict):
            dict_items.append(item)
            ident = item.get("id")
            watch = item.get("watchUrl")
            if isinstance(ident, str):
                if ident in seen_ids:
                    errors.append(f"{label}: /items/{index}/id: duplicate id")
                seen_ids.add(ident)
            if isinstance(watch, str):
                if watch in seen_urls:
                    errors.append(f"{label}: /items/{index}/watchUrl: duplicate watch URL")
                seen_urls.add(watch)
    order = _order_problem(dict_items)
    if order:
        errors.append(f"{label}: {order}")
    return errors


def load_json(path: Path) -> tuple[object | None, list[str]]:
    label = path.as_posix()
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return None, [f"{label}: could not read ({exc.__class__.__name__})"]
    if len(raw) > MAX_BYTES:
        return None, [f"{label}: file is larger than {MAX_BYTES} bytes"]
    if raw.startswith(b"\xef\xbb\xbf"):
        return None, [f"{label}: must not start with a byte-order mark"]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, [f"{label}: is not UTF-8"]
    try:
        return json.loads(text), []
    except json.JSONDecodeError:
        return None, [f"{label}: is not JSON"]


def validate_path(path: Path, platform: str) -> list[str]:
    document, errors = load_json(path)
    if errors:
        return errors
    if not isinstance(document, dict):
        return validate_document(document, platform, path.as_posix())
    items = document.get("items")
    if not isinstance(items, list):
        return validate_document(document, platform, path.as_posix())
    return _collect(document, platform, path.as_posix(), items)


def repository_files(root: Path) -> list[tuple[Path, str]]:
    return [
        (root / "data" / "arena-vods.json", "rumble"),
        (root / "data" / "arena" / "twitch.json", "twitch"),
        (root / "data" / "arena" / "youtube.json", "youtube"),
    ]


def validate_repository(root: Path) -> list[str]:
    errors: list[str] = []
    for path, platform in repository_files(root):
        errors.extend(validate_path(path, platform))
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Arena catalog JSON files.")
    parser.add_argument("--root", default=".", help="Repository root. Defaults to the working directory.")
    args = parser.parse_args(argv)
    root = Path(args.root)
    errors = validate_repository(root)
    if errors:
        for problem in errors:
            print(problem, file=sys.stderr)
        return 1
    for path, _platform in repository_files(root):
        document, _ = load_json(path)
        count = len(document["items"]) if isinstance(document, dict) and isinstance(document.get("items"), list) else 0
        print(f"{path.relative_to(root) if path.is_relative_to(root) else path}: {count}")
    print("arena catalog OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
