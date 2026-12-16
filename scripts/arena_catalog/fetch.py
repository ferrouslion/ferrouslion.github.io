"""Fetch Twitch and YouTube Arena catalogs through the official APIs.

Stdlib only. Callers inject an HTTP client in tests. Secret values are never
put in an exception message. A missing credential or a failed request raises
``FetchError`` and leaves the file to the caller.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import urlsplit

from scripts.arena_catalog.redact import redact

USER_AGENT = "FerrousLionSite/1.0"
TWITCH_LOGIN = "ferrouslion"
TWITCH_CHANNEL = "https://www.twitch.tv/ferrouslion"
TWITCH_SOURCE = "Twitch Helix Get Videos (user login ferrouslion, type=all)"
YOUTUBE_CHANNEL_ID = "UCpGXjtF4LLnHf9ES3fNwSQQ"
YOUTUBE_UPLOADS = "UUpGXjtF4LLnHf9ES3fNwSQQ"
YOUTUBE_CHANNEL = "https://www.youtube.com/channel/UCpGXjtF4LLnHf9ES3fNwSQQ"
YOUTUBE_SOURCE = (
    "YouTube Data API v3 (uploads playlist UUpGXjtF4LLnHf9ES3fNwSQQ + videos.list)"
)

MAX_TWITCH_PAGES = 50
MAX_YOUTUBE_PAGES = 40
_TWITCH_DURATION = re.compile(r"^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$", re.ASCII)
_YOUTUBE_DURATION = re.compile(
    r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$",
    re.ASCII,
)
_YOUTUBE_ID = re.compile(r"^[A-Za-z0-9_-]{11}$", re.ASCII)
_TWITCH_ID = re.compile(r"^[0-9]{1,20}$", re.ASCII)
_SCRIPT_CLOSE = re.compile(r"<\s*/\s*script", re.IGNORECASE)
_TWITCH_KINDS = frozenset({"archive", "highlight", "upload"})


class FetchError(Exception):
    """A safe, already-redacted reason to leave a catalog file unchanged."""


Http = Callable[..., dict]


def clean_secret(value: object) -> str | None:
    """Return a secret with surrounding whitespace removed, or None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or any(ch.isspace() for ch in text):
        return None
    return text


def format_z(instant: datetime) -> str:
    utc = instant.astimezone(timezone.utc).replace(microsecond=0)
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_timestamp(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return format_z(parsed)


def safe_title(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    title = " ".join(value.split())
    if not title or len(title) > 500:
        return None
    if any(ord(ch) < 32 for ch in title) or _SCRIPT_CLOSE.search(title):
        return None
    return title


def parse_twitch_duration(value: object) -> int | None:
    """Helix durations look like ``1h2m3s``, ``5m30s``, or ``45s``."""
    if not isinstance(value, str):
        return None
    match = _TWITCH_DURATION.fullmatch(value.strip())
    if match is None or not any(match.groups()):
        return None
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def parse_youtube_duration(value: object) -> int | None:
    """ISO 8601 durations from videos.list, such as ``PT1H2M3S``."""
    if not isinstance(value, str):
        return None
    match = _YOUTUBE_DURATION.fullmatch(value.strip())
    if match is None:
        return None
    if match.group(0) in ("P", "PT"):
        return None
    days = int(match.group(1) or 0)
    hours = int(match.group(2) or 0)
    minutes = int(match.group(3) or 0)
    seconds = int(match.group(4) or 0)
    if not any(match.groups()):
        return None
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def normalize_twitch_thumbnail(value: object) -> str | None:
    """Replace Helix ``%{width}`` / ``%{height}`` placeholders. Empty means null."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    text = text.replace("%{width}", "640").replace("%{height}", "360")
    text = text.replace("{width}", "640").replace("{height}", "360")
    if "%{" in text or "{width}" in text or "{height}" in text or "{" in text or "}" in text:
        return None
    parts = urlsplit(text)
    if parts.scheme != "https" or not parts.hostname:
        return None
    if parts.username or parts.password or parts.port not in (None, 443):
        return None
    return text


def _item(
    *,
    ident: str,
    title: str,
    published_at: str,
    watch_url: str,
    thumbnail: str | None,
    duration: int | None,
    kind: str,
) -> dict:
    return {
        "id": ident,
        "title": title,
        "publishedAt": published_at,
        "watchUrl": watch_url,
        "thumbnailUrl": thumbnail,
        "durationSeconds": duration,
        "kind": kind,
    }


def map_twitch_video(video: object) -> dict | None:
    if not isinstance(video, dict):
        return None
    raw_id = video.get("id")
    if isinstance(raw_id, int) and not isinstance(raw_id, bool):
        raw_id = str(raw_id)
    if not isinstance(raw_id, str) or _TWITCH_ID.fullmatch(raw_id.strip()) is None:
        return None
    ident = raw_id.strip()
    title = safe_title(video.get("title"))
    published = normalize_timestamp(video.get("published_at"))
    if title is None or published is None:
        return None
    kind = video.get("type")
    if not isinstance(kind, str) or kind.strip().lower() not in _TWITCH_KINDS:
        return None
    kind = kind.strip().lower()
    duration = parse_twitch_duration(video.get("duration"))
    return _item(
        ident=ident,
        title=title,
        published_at=published,
        watch_url=f"https://www.twitch.tv/videos/{ident}",
        thumbnail=normalize_twitch_thumbnail(video.get("thumbnail_url")),
        duration=duration,
        kind=kind,
    )


def youtube_kind(duration: int, *, replay: bool, title: str, description: str) -> str:
    """Live replay, short, or regular video. Upcoming and live-now never get here."""
    if replay:
        return "live"
    blob = (title + "\n" + description).lower()
    if duration <= 60 or (duration <= 180 and "#shorts" in blob):
        return "short"
    return "video"


def map_youtube_video(video: object, playlist_title: str = "", playlist_published: str = "") -> dict | None:
    if not isinstance(video, dict):
        return None
    raw_id = video.get("id")
    if not isinstance(raw_id, str) or _YOUTUBE_ID.fullmatch(raw_id) is None:
        return None
    snippet = video.get("snippet") if isinstance(video.get("snippet"), dict) else {}
    status = video.get("status") if isinstance(video.get("status"), dict) else {}
    details = video.get("contentDetails") if isinstance(video.get("contentDetails"), dict) else {}
    live_details = video.get("liveStreamingDetails") if isinstance(video.get("liveStreamingDetails"), dict) else {}
    privacy = status.get("privacyStatus")
    if privacy not in (None, "public"):
        return None
    broadcast = snippet.get("liveBroadcastContent") or "none"
    if broadcast in ("live", "upcoming"):
        return None
    duration = parse_youtube_duration(details.get("duration"))
    if duration is None:
        return None
    title = safe_title(snippet.get("title")) or safe_title(playlist_title)
    published = normalize_timestamp(snippet.get("publishedAt")) or normalize_timestamp(playlist_published)
    if title is None or published is None:
        return None
    description = snippet.get("description") if isinstance(snippet.get("description"), str) else ""
    replay = bool(live_details.get("actualEndTime") or live_details.get("actualStartTime"))
    kind = youtube_kind(duration, replay=replay, title=title, description=description)
    if kind == "short":
        watch = f"https://www.youtube.com/shorts/{raw_id}"
    else:
        watch = f"https://www.youtube.com/watch?v={raw_id}"
    return _item(
        ident=raw_id,
        title=title,
        published_at=published,
        watch_url=watch,
        thumbnail=f"https://i.ytimg.com/vi/{raw_id}/hqdefault.jpg",
        duration=duration,
        kind=kind,
    )


def sort_items(items: list[dict]) -> list[dict]:
    """Newest first. Equal timestamps break ties by id, ascending."""
    ordered = list(items)
    ordered.sort(key=lambda item: item["id"])
    ordered.sort(key=lambda item: item["publishedAt"], reverse=True)
    return ordered


def dedupe_items(items: list[dict]) -> list[dict]:
    seen: set[str] = set()
    unique: list[dict] = []
    for item in items:
        if item["id"] in seen:
            continue
        seen.add(item["id"])
        unique.append(item)
    return unique


def twitch_document(items: list[dict], now: datetime) -> dict:
    return {
        "platform": "twitch",
        "login": TWITCH_LOGIN,
        "channelUrl": TWITCH_CHANNEL,
        "source": TWITCH_SOURCE,
        "updatedAt": format_z(now),
        "items": sort_items(dedupe_items(items)),
    }


def youtube_document(items: list[dict], now: datetime) -> dict:
    return {
        "platform": "youtube",
        "channelId": YOUTUBE_CHANNEL_ID,
        "channelUrl": YOUTUBE_CHANNEL,
        "source": YOUTUBE_SOURCE,
        "updatedAt": format_z(now),
        "items": sort_items(dedupe_items(items)),
    }


class JsonHttp:
    """urllib JSON client. HTTP failures become FetchError without the URL."""

    def __init__(self, timeout: float = 20) -> None:
        self.timeout = timeout

    def request_json(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
    ) -> dict:
        request = urllib.request.Request(url, data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise FetchError(f"HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise FetchError("network error") from None
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise FetchError("response was not JSON") from None
        if not isinstance(payload, dict):
            raise FetchError("response was not a JSON object")
        return payload


def _helix_headers(client_id: str, token: str) -> dict[str, str]:
    return {
        "Client-Id": client_id,
        "Authorization": "Bearer " + token,
        "User-Agent": USER_AGENT,
    }


def fetch_twitch_items(client_id: str, client_secret: str, http: JsonHttp) -> list[dict]:
    """Currently available Helix videos for ferrouslion. Expired videos are absent."""
    try:
        body = urllib.parse.urlencode(
            {
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "client_credentials",
            }
        ).encode("utf-8")
        token_payload = http.request_json(
            "https://id.twitch.tv/oauth2/token",
            method="POST",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": USER_AGENT,
            },
            body=body,
        )
    except FetchError:
        raise FetchError("token request failed") from None
    token = token_payload.get("access_token") if isinstance(token_payload, dict) else None
    if not isinstance(token, str) or not token.strip() or any(ch.isspace() for ch in token):
        raise FetchError("token request returned no token")
    token = token.strip()
    try:
        user_payload = http.request_json(
            "https://api.twitch.tv/helix/users?" + urllib.parse.urlencode({"login": TWITCH_LOGIN}),
            headers=_helix_headers(client_id, token),
        )
    except FetchError:
        raise FetchError("user lookup failed") from None
    users = user_payload.get("data") if isinstance(user_payload, dict) else None
    user_id = ""
    if isinstance(users, list) and users and isinstance(users[0], dict):
        raw_user = users[0].get("id")
        if isinstance(raw_user, int) and not isinstance(raw_user, bool):
            raw_user = str(raw_user)
        if isinstance(raw_user, str):
            user_id = raw_user.strip()
    if not user_id:
        raise FetchError("user lookup returned no user")
    items: list[dict] = []
    dropped = 0
    seen_rows = 0
    cursor = ""
    seen_cursors: set[str] = set()
    for _page in range(MAX_TWITCH_PAGES):
        params = {"user_id": user_id, "type": "all", "first": "100"}
        if cursor:
            params["after"] = cursor
        try:
            payload = http.request_json(
                "https://api.twitch.tv/helix/videos?" + urllib.parse.urlencode(params),
                headers=_helix_headers(client_id, token),
            )
        except FetchError:
            raise FetchError("videos request failed") from None
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise FetchError("videos request returned no list")
        if not rows:
            break
        seen_rows += len(rows)
        for row in rows:
            item = map_twitch_video(row)
            if item is None:
                dropped += 1
            else:
                items.append(item)
        pagination = payload.get("pagination") if isinstance(payload, dict) else None
        next_cursor = ""
        if isinstance(pagination, dict) and isinstance(pagination.get("cursor"), str):
            next_cursor = pagination["cursor"].strip()
        if not next_cursor or next_cursor in seen_cursors:
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    if seen_rows and not items:
        raise FetchError("videos response had no usable videos")
    if dropped and not items:
        raise FetchError("videos response had no usable videos")
    return dedupe_items(sort_items(items))


def _youtube_url(path: str, params: dict[str, str], api_key: str) -> str:
    query = dict(params)
    query["key"] = api_key
    return "https://www.googleapis.com/youtube/v3/" + path + "?" + urllib.parse.urlencode(query)


def fetch_youtube_items(api_key: str, http: JsonHttp) -> list[dict]:
    """Public uploads, without upcoming or live-now placeholders."""
    playlist: list[dict] = []
    page_token = ""
    seen_tokens: set[str] = set()
    for _page in range(MAX_YOUTUBE_PAGES):
        params = {
            "part": "snippet,contentDetails",
            "playlistId": YOUTUBE_UPLOADS,
            "maxResults": "50",
        }
        if page_token:
            params["pageToken"] = page_token
        try:
            payload = http.request_json(
                _youtube_url("playlistItems", params, api_key),
                headers={"User-Agent": USER_AGENT},
            )
        except FetchError:
            raise FetchError("playlist request failed") from None
        rows = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise FetchError("playlist request returned no list")
        playlist.extend(row for row in rows if isinstance(row, dict))
        next_token = payload.get("nextPageToken") if isinstance(payload, dict) else None
        if not isinstance(next_token, str) or not next_token.strip():
            break
        next_token = next_token.strip()
        if next_token in seen_tokens:
            break
        seen_tokens.add(next_token)
        page_token = next_token
    metas: dict[str, tuple[str, str]] = {}
    order: list[str] = []
    for row in playlist:
        snippet = row.get("snippet") if isinstance(row.get("snippet"), dict) else {}
        content = row.get("contentDetails") if isinstance(row.get("contentDetails"), dict) else {}
        resource = snippet.get("resourceId") if isinstance(snippet.get("resourceId"), dict) else {}
        video_id = content.get("videoId") or resource.get("videoId")
        if not isinstance(video_id, str) or _YOUTUBE_ID.fullmatch(video_id) is None:
            continue
        if video_id in metas:
            continue
        title = snippet.get("title") if isinstance(snippet.get("title"), str) else ""
        published = snippet.get("publishedAt") if isinstance(snippet.get("publishedAt"), str) else ""
        metas[video_id] = (title, published)
        order.append(video_id)
    details: dict[str, dict] = {}
    for start in range(0, len(order), 50):
        batch = order[start : start + 50]
        params = {
            "part": "snippet,contentDetails,status,liveStreamingDetails",
            "id": ",".join(batch),
            "maxResults": "50",
        }
        try:
            payload = http.request_json(
                _youtube_url("videos", params, api_key),
                headers={"User-Agent": USER_AGENT},
            )
        except FetchError:
            raise FetchError("video details request failed") from None
        rows = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise FetchError("video details request returned no list")
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("id"), str):
                details[row["id"]] = row
    items: list[dict] = []
    for video_id in order:
        video = details.get(video_id)
        if video is None:
            continue
        title, published = metas.get(video_id, ("", ""))
        item = map_youtube_video(video, title, published)
        if item is not None:
            items.append(item)
    return dedupe_items(sort_items(items))


def canonical_items(items: object) -> list[dict]:
    if not isinstance(items, list):
        return []
    rows = []
    for item in items:
        if not isinstance(item, dict):
            return []
        rows.append(
            {
                "id": item.get("id"),
                "title": item.get("title"),
                "publishedAt": item.get("publishedAt"),
                "watchUrl": item.get("watchUrl"),
                "thumbnailUrl": item.get("thumbnailUrl"),
                "durationSeconds": item.get("durationSeconds"),
                "kind": item.get("kind"),
            }
        )
    return rows


def same_catalog(existing: object, new: dict) -> bool:
    """True when a rewrite would only change ``updatedAt``."""
    if not isinstance(existing, dict):
        return False
    for key in ("platform", "login", "channelId", "channelUrl", "source"):
        if key in new and existing.get(key) != new[key]:
            return False
    return canonical_items(existing.get("items")) == canonical_items(new.get("items"))


def safe_error(exc: BaseException, secrets: list[str]) -> str:
    if isinstance(exc, FetchError):
        return redact(str(exc), secrets)
    return "request failed"
