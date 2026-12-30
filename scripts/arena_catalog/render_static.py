"""Pre-render the newest Arena catalog cards into ``arena/index.html``.

The Arena page lists 3–5 static cards per platform so the catalog is readable
without JavaScript. This module reads the same JSON files the page fetches,
writes the same card markup ``site.js`` builds, and can fail a check when the
HTML drifts from the data. It does not open a socket.
"""

from __future__ import annotations

import argparse
import html
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from scripts.arena_catalog.validate import load_json, parse_timestamp, validate_path

STATIC_LIMIT = 5
ARENA_HTML = "arena/index.html"
HOME_HTML = "index.html"
HOME_RUMBLE_LIST = "featured-rumble"
HOME_YOUTUBE_LIST = "youtube-videos"
# Date-independent static line. site.js hydrates the live next stream.
HOME_SCHEDULE_STATUS_HTML = "See the weekly schedule"
CHRISTMAS_BREAK_START = "2026-12-21"
CHRISTMAS_BREAK_END = "2026-12-25"
CHRISTMAS_BREAK_HTML = "No streams this week &mdash; Christmas break. Streams resume Monday, Dec 28."
STREAM_SLOTS = {
    "Monday": {"end_hour": 19, "end_minute": 30, "time": "5:30 PM"},
    "Tuesday": {"end_hour": 19, "end_minute": 30, "time": "5:30 PM"},
    "Thursday": {"end_hour": 19, "end_minute": 30, "time": "5:30 PM"},
    "Friday": {"end_hour": 14, "end_minute": 0, "time": "12:00 PM"},
}
OVERRIDE_START = "2026-12-28"
OVERRIDE_END = "2027-01-01"
OVERRIDE_TIME = "1:30 PM"
OVERRIDE_WEEKDAYS = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"}
UTC_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
CHICAGO = ZoneInfo("America/Chicago")
PUBLISHED_AT = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$",
    re.ASCII,
)
DATE_KEY = re.compile(r"^\d{4}-\d{2}-\d{2}$", re.ASCII)
NOTICE_OPEN = re.compile(
    r"<article\b([^>]*\bclass=\"[^\"]*\bschedule-special\b[^\"]*\"[^>]*)>",
    re.IGNORECASE,
)

PLATFORMS = {
    "rumble": {
        "list_id": "arena-rumble",
        "count_id": "arena-rumble-count",
        "catalog": "data/arena-vods.json",
        "channel": "https://rumble.com/user/ferrouslion",
        "name": "Rumble",
        "watch": "Watch on Rumble",
        "empty": "No Rumble videos to show yet.",
    },
    "twitch": {
        "list_id": "arena-twitch",
        "count_id": "arena-twitch-count",
        "catalog": "data/arena/twitch.json",
        "channel": "https://www.twitch.tv/ferrouslion",
        "name": "Twitch",
        "watch": "Watch on Twitch",
        "empty": "No Twitch videos to show yet. Past broadcasts are only available for a limited time.",
    },
    "youtube": {
        "list_id": "arena-youtube",
        "count_id": "arena-youtube-count",
        "catalog": "data/arena/youtube.json",
        "channel": "https://www.youtube.com/@ferrouslion",
        "name": "YouTube",
        "watch": "Watch on YouTube",
        "empty": "No YouTube videos to show yet.",
    },
}

PLAY_GLYPH = (
    '<span class="play" aria-hidden="true"><span>'
    '<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
    '<path d="M8 5v14l11-7z"></path></svg></span></span>'
)


class RenderError(Exception):
    """The Arena page or a catalog file could not be rendered."""


def _https_url(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    parts = urlsplit(value.strip())
    if parts.scheme != "https" or parts.username or parts.password or not parts.hostname:
        return None
    return value.strip()


def _rumble_url(value: object) -> str | None:
    url = _https_url(value)
    if url is None:
        return None
    host = (urlsplit(url).hostname or "").lower()
    if host != "rumble.com":
        return None
    return url


def _youtube_watch(value: object, item_id: str) -> str | None:
    url = _https_url(value)
    if url is None:
        return None
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host == "youtu.be":
        path_id = parts.path.lstrip("/").split("/")[0]
        return url if path_id == item_id else None
    if host not in {"www.youtube.com", "youtube.com"}:
        return None
    bits = [part for part in parts.path.split("/") if part]
    if bits[:2] == ["shorts", item_id]:
        return url
    query = dict(pair.split("=", 1) for pair in parts.query.split("&") if "=" in pair)
    if bits[:1] == ["watch"] and query.get("v") == item_id:
        return url
    return None


def _twitch_watch(value: object, item_id: str) -> str | None:
    url = _https_url(value)
    if url is None:
        return None
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host not in {"www.twitch.tv", "twitch.tv"}:
        return None
    bits = [part for part in parts.path.split("/") if part]
    if bits[:2] == ["videos", item_id]:
        return url
    return None


def valid_item(item: object, platform: str) -> dict | None:
    """Return a card record, or None when ``site.js`` would drop the row."""
    if not isinstance(item, dict):
        return None
    ident = item.get("id").strip() if isinstance(item.get("id"), str) else ""
    title = item.get("title").strip() if isinstance(item.get("title"), str) else ""
    if not ident or not title:
        return None
    published_at = item.get("publishedAt").strip() if isinstance(item.get("publishedAt"), str) else ""
    if PUBLISHED_AT.fullmatch(published_at) is None:
        return None
    published = parse_timestamp(published_at)
    if published is None:
        return None
    if platform == "rumble":
        watch = _rumble_url(item.get("watchUrl"))
        kind = ""
    elif platform == "twitch":
        watch = _twitch_watch(item.get("watchUrl"), ident)
        kind = item.get("kind") if isinstance(item.get("kind"), str) else ""
        if kind not in {"archive", "highlight", "upload"}:
            return None
    else:
        watch = _youtube_watch(item.get("watchUrl"), ident)
        kind = item.get("kind") if isinstance(item.get("kind"), str) else ""
        if kind not in {"video", "live", "short"}:
            return None
    if not watch:
        return None
    record = {
        "id": ident,
        "title": title,
        "publishedAt": published_at,
        "publishedTime": published.timestamp(),
        "watchUrl": watch,
        "kind": kind,
    }
    if "thumbnailUrl" in item and item.get("thumbnailUrl") not in (None, ""):
        thumb = _https_url(item.get("thumbnailUrl"))
        if thumb is None:
            return None
        record["thumbnailUrl"] = thumb
    if "durationSeconds" in item and item.get("durationSeconds") not in (None, ""):
        duration = item.get("durationSeconds")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)):
            return None
        if isinstance(duration, float) and not math.isfinite(duration):
            return None
        if duration < 0:
            return None
        record["durationSeconds"] = duration
    return record


def unique_newest(items: list[dict]) -> list[dict]:
    ranked = sorted(items, key=lambda row: (-row["publishedTime"], row["id"]))
    seen_id: set[str] = set()
    seen_url: set[str] = set()
    unique: list[dict] = []
    for item in ranked:
        if item["id"] in seen_id or item["watchUrl"] in seen_url:
            continue
        seen_id.add(item["id"])
        seen_url.add(item["watchUrl"])
        unique.append(item)
    return unique


def format_catalog_date(iso: str) -> str:
    published = parse_timestamp(iso)
    if published is None:
        return ""
    local = published.astimezone(CHICAGO)
    hour = local.strftime("%I").lstrip("0") or "12"
    return f"{local.strftime('%b')} {local.day}, {local.year}, {hour}:{local.strftime('%M')} {local.strftime('%p')} CT"


def format_duration(seconds: object) -> str:
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return ""
    if isinstance(seconds, float) and not math.isfinite(seconds):
        return ""
    if seconds < 0:
        return ""
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    parts: list[str] = []
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if secs or not parts:
        parts.append(f"{secs}s")
    return " ".join(parts)


def arena_badge(platform: str, kind: str) -> str:
    if platform == "twitch":
        return {"archive": "Past broadcast", "highlight": "Highlight", "upload": "Upload"}.get(kind, "")
    if platform == "youtube":
        return {"short": "Short", "live": "Live replay"}.get(kind, "")
    return ""


def _escape(value: str) -> str:
    return html.escape(value, quote=True)


def render_card(item: dict, platform: str) -> str:
    spec = PLATFORMS[platform]
    title = _escape(item["title"])
    watch = _escape(item["watchUrl"])
    thumb_html = ""
    thumb_class = "video-thumb"
    if item.get("thumbnailUrl"):
        thumb_html = (
            f'<img alt="Thumbnail for {title}" width="640" height="360" '
            f'loading="lazy" decoding="async" src="{_escape(item["thumbnailUrl"])}">'
        )
    else:
        thumb_class = "video-thumb is-fallback"
    badge = arena_badge(platform, item.get("kind") or "")
    badge_html = f'<span class="tag">{_escape(badge)}</span>' if badge else ""
    date_label = _escape(format_catalog_date(item["publishedAt"]))
    facts = (
        f'<time datetime="{_escape(item["publishedAt"])}">{date_label}</time>'
    )
    duration_label = format_duration(item.get("durationSeconds"))
    if duration_label:
        facts += (
            '<span aria-hidden="true">·</span>'
            f'<span class="arena-duration"><span class="sr-only">Duration </span>{_escape(duration_label)}</span>'
        )
    return (
        "            <li>\n"
        f'              <a class="card video-card hairline hairline-hover rumble-card" href="{watch}" '
        'target="_blank" rel="noopener noreferrer">\n'
        f'                <div class="{thumb_class}">{thumb_html}{PLAY_GLYPH}{badge_html}</div>\n'
        '                <div class="video-meta">\n'
        f"                  <h3>{title}</h3>\n"
        f'                  <p class="arena-facts">{facts}</p>\n'
        f'                  <p class="rumble-watch">{_escape(spec["watch"])}'
        '<span class="sr-only"> (opens in a new tab)</span></p>\n'
        "                </div>\n"
        "              </a>\n"
        "            </li>"
    )


def render_empty(platform: str, channel_url: str) -> str:
    spec = PLATFORMS[platform]
    label = spec["name"] + " channel"
    return (
        '            <li class="card hairline rumble-empty arena-empty">\n'
        f'              <p>{_escape(spec["empty"])}</p>\n'
        f'              <a href="{_escape(channel_url)}" target="_blank" rel="noopener noreferrer">'
        f'{_escape(label)}<span class="sr-only"> (opens in a new tab)</span></a>\n'
        "            </li>"
    )


def catalog_channel(platform: str, value: object, fallback: str) -> str:
    url = _https_url(value if isinstance(value, str) else "")
    if url is None:
        return fallback
    host = (urlsplit(url).hostname or "").lower()
    if platform == "rumble" and host == "rumble.com":
        return url
    if platform == "twitch" and host in {"twitch.tv", "www.twitch.tv"}:
        return url
    if platform == "youtube" and host in {"youtube.com", "www.youtube.com", "youtu.be"}:
        return url
    return fallback


def load_platform_items(root: Path, platform: str) -> tuple[list[dict], str]:
    spec = PLATFORMS[platform]
    path = root / spec["catalog"]
    problems = validate_path(path, platform)
    if problems:
        raise RenderError(problems[0])
    document, errors = load_json(path)
    if errors or not isinstance(document, dict) or not isinstance(document.get("items"), list):
        raise RenderError(f"{spec['catalog']}: catalog could not be read")
    channel = catalog_channel(platform, document.get("channelUrl"), spec["channel"])
    items = [record for record in (valid_item(row, platform) for row in document["items"]) if record]
    return unique_newest(items), channel


def render_list_inner(items: list[dict], platform: str, channel_url: str) -> str:
    shown = items[:STATIC_LIMIT]
    if not shown:
        body = render_empty(platform, channel_url)
    else:
        body = "\n".join(render_card(item, platform) for item in shown)
    return "\n" + body + "\n          "


def count_label(total: int) -> str:
    if total <= 0:
        return ""
    if total == 1:
        return "1 video"
    return f"{total} videos"


def _replace_ul(html_text: str, list_id: str, inner: str) -> str:
    marker = f'id="{list_id}"'
    marker_at = html_text.find(marker)
    if marker_at < 0:
        raise RenderError(f"arena/index.html is missing {marker}")
    if html_text.find(marker, marker_at + len(marker)) != -1:
        raise RenderError(f"arena/index.html has more than one {marker}")
    open_at = html_text.rfind("<ul", 0, marker_at)
    if open_at < 0:
        raise RenderError(f"arena/index.html is missing the list for {list_id}")
    open_end = html_text.find(">", marker_at)
    close_at = html_text.find("</ul>", open_end)
    if open_end < 0 or close_at < 0:
        raise RenderError(f"arena/index.html list {list_id} is not closed")
    opening = html_text[open_at : open_end + 1]
    opening = opening.replace('aria-busy="true"', 'aria-busy="false"')
    return html_text[:open_at] + opening + inner + html_text[close_at:]


def _replace_count(html_text: str, count_id: str, label: str) -> str:
    pattern = re.compile(
        rf'(<p class="arena-count" id="{re.escape(count_id)}">)(.*?)(</p>)',
        re.DOTALL,
    )
    match = pattern.search(html_text)
    if match is None:
        raise RenderError(f"arena/index.html is missing #{count_id}")
    return html_text[: match.start()] + match.group(1) + html.escape(label) + match.group(3) + html_text[match.end() :]


def chicago_today(now: datetime | None = None) -> str:
    moment = now.astimezone(CHICAGO) if now is not None else datetime.now(CHICAGO)
    return moment.date().isoformat()


def _attr(attrs: str, name: str) -> str:
    match = re.search(rf'\b{re.escape(name)}="([^"]*)"', attrs)
    return match.group(1) if match else ""


def notice_is_active(attrs: str, today: str) -> bool:
    event_day = _attr(attrs, "data-date")
    if DATE_KEY.fullmatch(event_day) is None:
        return False
    start_day = _attr(attrs, "data-start")
    if start_day and DATE_KEY.fullmatch(start_day) is None:
        return False
    if start_day and today < start_day:
        return False
    return today <= event_day


def _set_notice_hidden(open_tag: str, hidden: bool) -> str:
    stripped = re.sub(r"\s+hidden\b", "", open_tag)
    if not hidden:
        return stripped
    if stripped.endswith(">"):
        return stripped[:-1] + " hidden>"
    return stripped


def apply_schedule_state(html_text: str, today: str) -> str:
    notices = list(NOTICE_OPEN.finditer(html_text))
    if not notices:
        raise RenderError("arena/index.html is missing the schedule notice")
    on_break = False
    pieces: list[str] = []
    cursor = 0
    for match in notices:
        attrs = match.group(1)
        show = notice_is_active(attrs, today)
        if show and _attr(attrs, "data-kind") != "override":
            on_break = True
        pieces.append(html_text[cursor : match.start()])
        pieces.append(_set_notice_hidden(match.group(0), hidden=not show))
        cursor = match.end()
    pieces.append(html_text[cursor:])
    text = "".join(pieces)
    status = "On break" if on_break else "Regular schedule"
    pattern = re.compile(
        r'(<p class="arena-note" id="arena-schedule-status">)(.*?)(</p>)',
        re.DOTALL,
    )
    found = pattern.search(text)
    if found is None:
        raise RenderError("arena/index.html is missing #arena-schedule-status")
    return text[: found.start()] + found.group(1) + status + found.group(3) + text[found.end() :]


def render_arena_html(root: Path, html_text: str | None = None, *, today: str | None = None) -> str:
    path = root / ARENA_HTML
    text = html_text if html_text is not None else path.read_text(encoding="utf-8")
    for platform, spec in PLATFORMS.items():
        items, channel = load_platform_items(root, platform)
        text = _replace_ul(text, spec["list_id"], render_list_inner(items, platform, channel))
        text = _replace_count(text, spec["count_id"], count_label(len(items)))
    return apply_schedule_state(text, today or chicago_today())


def format_home_rumble_date(iso: str) -> str:
    published = parse_timestamp(iso)
    if published is None:
        return ""
    local = published.astimezone(CHICAGO)
    return f"{UTC_MONTHS[local.month - 1]} {local.day}, {local.year}"


def format_home_youtube_date(iso: str) -> str:
    published = parse_timestamp(iso)
    if published is None:
        return ""
    utc = published.astimezone(timezone.utc)
    return f"{UTC_MONTHS[utc.month - 1]} {utc.day}, {utc.year}"


def easter_sunday_key(year: int) -> str:
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return f"{year:04d}-{month:02d}-{day:02d}"


def thanksgiving_key(year: int) -> str:
    november_first = datetime(year, 11, 1, tzinfo=CHICAGO)
    first_thursday = 1 + ((3 - november_first.weekday()) % 7)
    return f"{year:04d}-11-{first_thursday + 21:02d}"


def is_always_off_day(date_key: str) -> bool:
    year = int(date_key[:4])
    if date_key[5:] == "12-25":
        return True
    if date_key == easter_sunday_key(year):
        return True
    return date_key == thanksgiving_key(year)


def next_homepage_stream(now: datetime | None = None) -> str:
    moment = now.astimezone(CHICAGO) if now is not None else datetime.now(CHICAGO)
    today = moment.date()
    for offset in range(21):
        day = today + timedelta(days=offset)
        key = day.isoformat()
        if CHRISTMAS_BREAK_START <= key <= CHRISTMAS_BREAK_END:
            continue
        if is_always_off_day(key):
            continue
        weekday = WEEKDAYS[day.weekday()]
        if OVERRIDE_START <= key <= OVERRIDE_END:
            if weekday not in OVERRIDE_WEEKDAYS:
                continue
            return f"{weekday}, {UTC_MONTHS[day.month - 1]} {day.day} · {OVERRIDE_TIME} CT"
        slot = STREAM_SLOTS.get(weekday)
        if slot is None:
            continue
        if offset == 0:
            minutes_now = moment.hour * 60 + moment.minute
            if minutes_now >= slot["end_hour"] * 60 + slot["end_minute"]:
                continue
        return f"{weekday}, {UTC_MONTHS[day.month - 1]} {day.day} · {slot['time']} CT"
    return ""


def homepage_schedule_status(now: datetime | None = None) -> str:
    """Live next-stream line for a Chicago instant. The static HTML uses a fallback."""
    moment = now.astimezone(CHICAGO) if now is not None else datetime.now(CHICAGO)
    today = moment.date().isoformat()
    if CHRISTMAS_BREAK_START <= today <= CHRISTMAS_BREAK_END:
        return CHRISTMAS_BREAK_HTML
    nxt = next_homepage_stream(moment)
    if not nxt:
        raise RenderError("homepage schedule could not compute the next stream")
    return "Next stream: " + nxt


def homepage_static_schedule_status() -> str:
    """Non-date-perishable homepage status written into ``index.html``."""
    return HOME_SCHEDULE_STATUS_HTML


def _replace_home_ul(html_text: str, list_id: str, inner: str) -> str:
    marker = f'id="{list_id}"'
    marker_at = html_text.find(marker)
    if marker_at < 0:
        raise RenderError(f"index.html is missing {marker}")
    if html_text.find(marker, marker_at + len(marker)) != -1:
        raise RenderError(f"index.html has more than one {marker}")
    open_at = html_text.rfind("<ul", 0, marker_at)
    open_end = html_text.find(">", marker_at)
    close_at = html_text.find("</ul>", open_end)
    if open_at < 0 or open_end < 0 or close_at < 0:
        raise RenderError(f"index.html list {list_id} is not closed")
    return html_text[:open_at] + html_text[open_at : open_end + 1] + inner + html_text[close_at:]


def render_home_rumble_card(item: dict) -> str:
    title = _escape(item["title"])
    watch = _escape(item["watchUrl"])
    thumb_html = ""
    thumb_class = "video-thumb"
    if item.get("thumbnailUrl"):
        thumb_html = (
            f'<img alt="" width="640" height="360" loading="lazy" decoding="async" '
            f'src="{_escape(item["thumbnailUrl"])}">'
        )
    else:
        thumb_class = "video-thumb is-fallback"
    date_label = _escape(format_home_rumble_date(item["publishedAt"]))
    return (
        "              <li>\n"
        f'                <a class="card video-card hairline hairline-hover rumble-card" href="{watch}" '
        'target="_blank" rel="noopener noreferrer">\n'
        f'                  <div class="{thumb_class}">{thumb_html}{PLAY_GLYPH}</div>\n'
        '                  <div class="video-meta">\n'
        f"                    <h3>{title}</h3>\n"
        f'                    <p><time datetime="{_escape(item["publishedAt"])}">{date_label}</time></p>\n'
        '                    <p class="rumble-watch">Watch on Rumble</p>\n'
        "                  </div>\n"
        "                </a>\n"
        "              </li>"
    )


def render_home_rumble_empty(channel_url: str) -> str:
    return (
        '              <li class="card hairline rumble-empty">\n'
        "                <p>No Rumble video to show yet.</p>\n"
        f'                <a href="{_escape(channel_url)}" target="_blank" rel="noopener noreferrer">'
        "Visit Rumble channel</a>\n"
        "              </li>"
    )


def render_home_youtube_card(item: dict) -> str:
    title = _escape(item["title"])
    watch = _escape(item["watchUrl"])
    thumb_html = ""
    thumb_class = "video-thumb"
    if item.get("thumbnailUrl"):
        thumb_html = (
            f'<img alt="" width="640" height="360" loading="lazy" decoding="async" '
            f'src="{_escape(item["thumbnailUrl"])}">'
        )
    else:
        thumb_class = "video-thumb is-fallback"
    date_label = _escape(format_home_youtube_date(item["publishedAt"]))
    return (
        "              <li>\n"
        f'                <a class="card video-card hairline hairline-hover" href="{watch}" '
        'target="_blank" rel="noopener noreferrer">\n'
        f'                  <div class="{thumb_class}">{thumb_html}{PLAY_GLYPH}<span class="tag">Short</span></div>\n'
        '                  <div class="video-meta">\n'
        f"                    <h3>{title}</h3>\n"
        f"                    <p>{date_label}</p>\n"
        "                  </div>\n"
        "                </a>\n"
        "              </li>"
    )


def render_home_youtube_empty() -> str:
    return (
        '              <li class="card hairline feed-empty">\n'
        "                <p>No YouTube Short to show yet.</p>\n"
        "              </li>"
    )


def load_home_rumble_items(html_text: str) -> tuple[list[dict], str]:
    from scripts.rumble_vods.html_block import parse_block
    from scripts.rumble_vods.validate import VodError

    try:
        data = parse_block(html_text)
    except VodError as exc:
        raise RenderError(str(exc)) from exc
    channel = catalog_channel("rumble", data.get("channelUrl"), PLATFORMS["rumble"]["channel"])
    raw_items = data.get("items")
    if not isinstance(raw_items, list):
        raise RenderError("featured-rumble-data items must be a list")
    items = [record for record in (valid_item(row, "rumble") for row in raw_items) if record]
    return unique_newest(items), channel


def load_home_youtube_short(root: Path) -> dict | None:
    items, _channel = load_platform_items(root, "youtube")
    for item in items:
        if item.get("kind") == "short":
            return item
    return None


def apply_homepage_notices(html_text: str, today: str) -> str:
    notices = list(NOTICE_OPEN.finditer(html_text))
    if not notices:
        return html_text
    pieces: list[str] = []
    cursor = 0
    for match in notices:
        show = notice_is_active(match.group(1), today)
        pieces.append(html_text[cursor : match.start()])
        pieces.append(_set_notice_hidden(match.group(0), hidden=not show))
        cursor = match.end()
    pieces.append(html_text[cursor:])
    return "".join(pieces)


def render_homepage_rumble_card(html_text: str) -> str:
    items, channel = load_home_rumble_items(html_text)
    inner = (
        "\n" + (render_home_rumble_card(items[0]) if items else render_home_rumble_empty(channel)) + "\n            "
    )
    return _replace_home_ul(html_text, HOME_RUMBLE_LIST, inner)


def render_homepage_html(
    root: Path,
    html_text: str | None = None,
    *,
    now: datetime | None = None,
    apply_notices: bool = True,
) -> str:
    path = root / HOME_HTML
    text = html_text if html_text is not None else path.read_text(encoding="utf-8")
    text = render_homepage_rumble_card(text)
    short = load_home_youtube_short(root)
    youtube_inner = "\n" + (render_home_youtube_card(short) if short else render_home_youtube_empty()) + "\n            "
    text = _replace_home_ul(text, HOME_YOUTUBE_LIST, youtube_inner)
    if apply_notices:
        moment = now.astimezone(CHICAGO) if now is not None else datetime.now(CHICAGO)
        text = apply_homepage_notices(text, moment.date().isoformat())
    pattern = re.compile(
        r'(<p class="schedule-status" id="home-schedule-status">)(.*?)(</p>)',
        re.DOTALL,
    )
    found = pattern.search(text)
    if found is None:
        raise RenderError("index.html is missing #home-schedule-status")
    status = homepage_static_schedule_status()
    return text[: found.start()] + found.group(1) + status + found.group(3) + text[found.end() :]


def check_homepage_static(root: Path, *, now: datetime | None = None) -> list[str]:
    path = root / HOME_HTML
    try:
        current = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"{HOME_HTML}: could not read ({exc.__class__.__name__})"]
    try:
        # Cards and the durable fallback must match. Notice visibility is left
        # as authored so a Chicago date rollover does not fail the check.
        expected = render_homepage_html(root, current, now=now, apply_notices=False)
    except RenderError as exc:
        return [str(exc)]
    if current != expected:
        return [
            f"{HOME_HTML}: static homepage cards or the schedule status are out of date. "
            "Run python3 -m scripts.arena_catalog.render_static --root ."
        ]
    if "[Day, Date]" in current or "[Time]" in current:
        return [f"{HOME_HTML}: remove bracketed schedule placeholders"]
    return []


def write_homepage_html(root: Path, *, now: datetime | None = None) -> bool:
    path = root / HOME_HTML
    current = path.read_text(encoding="utf-8")
    rendered = render_homepage_html(root, current, now=now)
    if rendered == current:
        return False
    path.write_text(rendered, encoding="utf-8")
    return True


def check_static_cards(root: Path) -> list[str]:
    path = root / ARENA_HTML
    try:
        current = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"{ARENA_HTML}: could not read ({exc.__class__.__name__})"]
    try:
        expected = render_arena_html(root, current)
    except RenderError as exc:
        return [str(exc)]
    if current != expected:
        return [
            f"{ARENA_HTML}: static Arena cards or the schedule notice are out of date. "
            "Run python3 -m scripts.arena_catalog.render_static --root ."
        ]
    if "The video catalog needs JavaScript." in current:
        return [f"{ARENA_HTML}: remove the old JavaScript-only catalog sentence"]
    if 'id="live-status"' in current or 'id="arena-live-title"' in current:
        return [f"{ARENA_HTML}: remove the Live broadcast section"]
    return []


def write_arena_html(root: Path) -> bool:
    path = root / ARENA_HTML
    current = path.read_text(encoding="utf-8")
    rendered = render_arena_html(root, current)
    if rendered == current:
        return False
    path.write_text(rendered, encoding="utf-8")
    return True


def _append_changed(result_dir: Path, rel: str) -> None:
    listing = result_dir / "changed.txt"
    existing = []
    if listing.is_file():
        existing = [line.strip() for line in listing.read_text(encoding="utf-8").splitlines() if line.strip()]
    if rel not in existing:
        existing.append(rel)
        listing.write_text("".join(path + "\n" for path in existing), encoding="utf-8")


def _ensure_pr_files(result_dir: Path) -> None:
    title = result_dir / "pr-title.txt"
    body = result_dir / "pr-body.md"
    message = result_dir / "commit-message.txt"
    if not title.is_file():
        title.write_text("Refresh Arena video catalog\n", encoding="utf-8")
    if not body.is_file():
        body.write_text(
            "## Arena catalog refresh\n\n"
            "Updates the Arena catalog files and the static cards on `/arena/`.\n"
            "This pull request does not merge itself.\n",
            encoding="utf-8",
        )
    if not message.is_file():
        message.write_text("Refresh Arena video catalog\n", encoding="utf-8")


def sync_result_dir(root: Path, result_dir: Path, *, html_changed: bool, home_changed: bool = False) -> None:
    result_dir.mkdir(parents=True, exist_ok=True)
    if html_changed:
        _append_changed(result_dir, ARENA_HTML)
        _ensure_pr_files(result_dir)
    if home_changed:
        _append_changed(result_dir, HOME_HTML)
        _ensure_pr_files(result_dir)
    listing = result_dir / "changed.txt"
    if listing.is_file() and listing.read_text(encoding="utf-8").strip():
        _ensure_pr_files(result_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render or check static Arena catalog cards.")
    parser.add_argument("--root", default=".")
    parser.add_argument("--check", action="store_true", help="Fail when the static cards drift from the JSON.")
    parser.add_argument("--check-home", action="store_true", help="Fail when the homepage static cards drift.")
    parser.add_argument("--result-dir", help="Append rewritten HTML paths to changed.txt.")
    args = parser.parse_args(argv)
    root = Path(args.root)
    if args.check or args.check_home:
        errors = []
        if args.check:
            errors.extend(check_static_cards(root))
        if args.check_home:
            errors.extend(check_homepage_static(root))
        if errors:
            for problem in errors:
                print(problem, file=sys.stderr)
            return 1
        if args.check:
            print("arena static cards OK")
        if args.check_home:
            print("homepage static cards OK")
        return 0
    try:
        changed = write_arena_html(root)
        home_changed = write_homepage_html(root)
    except (OSError, RenderError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.result_dir:
        sync_result_dir(root, Path(args.result_dir), html_changed=changed, home_changed=home_changed)
    if changed or home_changed:
        print("static cards updated")
    else:
        print("static cards unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
