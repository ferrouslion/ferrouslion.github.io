"""Refresh the Fortnite card in ``data/game-stats.json``.

Stdlib only. A missing ``FORTNITE_API_KEY``, a failed request, or an invalid
payload leaves the existing Fortnite entry and its ``as_of_ct`` unchanged.
Manual and unavailable games are always copied verbatim. When the ``games``
payload is unchanged, the file is not rewritten.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from scripts.game_stats.validate import (
    GAME_ORDER,
    STATS_REL,
    load_json,
    validate_document,
)

CHICAGO = ZoneInfo("America/Chicago")
API_URL = "https://fortnite-api.com/v2/stats/br/v2"
ACCOUNT_NAME = "FerrousLion"
USER_AGENT = "FerrousLionSite/1.0"
TIMEOUT_SECONDS = 20
SOURCE = "Epic FerrousLion via fortnite-api.com; not a live feed"

HttpGet = Callable[[str, dict[str, str], float], tuple[int, bytes]]


class UpdateError(Exception):
    """A safe reason to keep the existing Fortnite snapshot."""


def chicago_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(CHICAGO)
    if now.tzinfo is None:
        return now.replace(tzinfo=CHICAGO)
    return now.astimezone(CHICAGO)


def format_ct(now: datetime) -> str:
    local = chicago_now(now)
    hour = local.strftime("%I").lstrip("0") or "12"
    minute = local.strftime("%M")
    ampm = local.strftime("%p")
    return f"{local.strftime('%b')} {local.day}, {local.year}, {hour}:{minute} {ampm} CT"


def clean_secret(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def round_half_up(value: float, digits: int) -> float:
    factor = 10 ** digits
    return math.floor(value * factor + 0.5) / factor


def _as_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or number < 0:
        return None
    return number


def _as_int(value: object) -> int | None:
    number = _as_number(value)
    if number is None or not float(number).is_integer():
        return None
    return int(number)


def default_http_get(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", None) or response.getcode()
            return int(status), response.read()
    except urllib.error.HTTPError as exc:
        body = b""
        try:
            body = exc.read()
        except Exception:
            body = b""
        return int(exc.code), body
    except TimeoutError as exc:
        raise UpdateError("Fortnite stats request timed out") from exc
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
            raise UpdateError("Fortnite stats request timed out") from exc
        raise UpdateError("Fortnite stats request failed") from exc


def stats_url(time_window: str) -> str:
    query = urllib.parse.urlencode({"name": ACCOUNT_NAME, "timeWindow": time_window})
    return f"{API_URL}?{query}"


def fetch_window(
    time_window: str,
    api_key: str,
    *,
    http_get: HttpGet = default_http_get,
    timeout: float = TIMEOUT_SECONDS,
) -> dict:
    headers = {
        "Authorization": api_key,
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    try:
        status, body = http_get(stats_url(time_window), headers, timeout)
    except UpdateError:
        raise
    except TimeoutError as exc:
        raise UpdateError("Fortnite stats request timed out") from exc
    except Exception as exc:
        raise UpdateError("Fortnite stats request failed") from exc
    if status != 200:
        raise UpdateError(f"Fortnite stats request returned HTTP {status}")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateError("Fortnite stats response was not JSON") from exc
    if not isinstance(payload, dict):
        raise UpdateError("Fortnite stats response was not an object")
    if payload.get("status") not in (None, 200):
        raise UpdateError("Fortnite stats response status was not 200")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise UpdateError("Fortnite stats response was missing data")
    return data


def _input_all(data: dict) -> dict:
    stats = data.get("stats")
    if not isinstance(stats, dict):
        raise UpdateError("Fortnite stats response was missing stats")
    all_input = stats.get("all")
    if not isinstance(all_input, dict):
        raise UpdateError("Fortnite stats response was missing combined input stats")
    return all_input


def _overall_metrics(block: object, label: str) -> dict:
    if not isinstance(block, dict):
        raise UpdateError(f"Fortnite {label} stats were missing")
    matches = _as_int(block.get("matches"))
    wins = _as_int(block.get("wins"))
    kills = _as_int(block.get("kills"))
    minutes = _as_int(block.get("minutesPlayed"))
    kd = _as_number(block.get("kd"))
    win_rate = _as_number(block.get("winRate"))
    if None in (matches, wins, kills, minutes, kd, win_rate):
        raise UpdateError(f"Fortnite {label} stats were missing required fields")
    assert matches is not None and wins is not None and kills is not None
    assert minutes is not None and kd is not None and win_rate is not None
    if wins > matches:
        raise UpdateError(f"Fortnite {label} wins exceeded matches")
    if win_rate > 100:
        raise UpdateError(f"Fortnite {label} win rate was out of range")
    return {
        "matches": matches,
        "wins": wins,
        "win_rate": round_half_up(win_rate, 1),
        "kills": kills,
        "kd": round_half_up(kd, 2),
        "minutes_played": minutes,
    }


def _mode_metrics(block: object, mode: str, label: str) -> dict:
    if not isinstance(block, dict):
        raise UpdateError(f"Fortnite {label} mode stats were missing")
    matches = _as_int(block.get("matches"))
    wins = _as_int(block.get("wins"))
    kd = _as_number(block.get("kd"))
    if None in (matches, wins, kd):
        raise UpdateError(f"Fortnite {label} mode stats were missing required fields")
    assert matches is not None and wins is not None and kd is not None
    if wins > matches:
        raise UpdateError(f"Fortnite {label} mode wins exceeded matches")
    return {
        "mode": mode,
        "label": label,
        "matches": matches,
        "wins": wins,
        "kd": round_half_up(kd, 2),
    }


def metrics_from_payloads(season: dict, lifetime: dict) -> dict:
    battle = season.get("battlePass")
    if not isinstance(battle, dict):
        battle = lifetime.get("battlePass")
    if not isinstance(battle, dict):
        raise UpdateError("Fortnite battle pass stats were missing")
    level = _as_int(battle.get("level"))
    progress = _as_int(battle.get("progress"))
    if level is None or progress is None or progress > 100:
        raise UpdateError("Fortnite battle pass stats were missing required fields")
    season_all = _input_all(season)
    lifetime_all = _input_all(lifetime)
    return {
        "battle_pass": {
            "level": level,
            "progress_percent": progress,
            "next_level": level + 1,
        },
        "season_overall": _overall_metrics(season_all.get("overall"), "season overall"),
        "season_modes": [
            _mode_metrics(season_all.get("solo"), "solo", "Solo"),
            _mode_metrics(season_all.get("duo"), "duo", "Duo"),
            _mode_metrics(season_all.get("squad"), "squad", "Squad"),
            _mode_metrics(season_all.get("ltm"), "ltm", "LTM"),
        ],
        "lifetime_overall": _overall_metrics(lifetime_all.get("overall"), "lifetime overall"),
    }


def games_equal(left: object, right: object) -> bool:
    return json.dumps(left, sort_keys=True, ensure_ascii=False) == json.dumps(
        right, sort_keys=True, ensure_ascii=False
    )


def fortnite_stats_equal(existing: dict, candidate_metrics: dict) -> bool:
    current = existing.get("verified_metrics")
    return games_equal(current, candidate_metrics)


def write_json_atomic(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass


def _warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)


def update_game_stats(
    root: Path,
    *,
    env: dict[str, str] | None = None,
    now: datetime | None = None,
    http_get: HttpGet = default_http_get,
) -> str:
    path = root / STATS_REL
    document, errors = load_json(path)
    if errors:
        raise SystemExit("\n".join(errors))
    problems = validate_document(document)
    if problems:
        raise SystemExit("existing data/game-stats.json failed validation")
    assert isinstance(document, dict)
    games = document.get("games")
    assert isinstance(games, list)

    existing_games = copy.deepcopy(games)
    candidate_games = copy.deepcopy(games)
    fortnite = candidate_games[0]
    if not isinstance(fortnite, dict) or fortnite.get("slug") != "fortnite":
        raise SystemExit("existing Fortnite entry is missing")

    environ = env if env is not None else os.environ
    api_key = clean_secret(environ.get("FORTNITE_API_KEY"))
    stamp = chicago_now(now)

    if api_key is None:
        _warn("FORTNITE_API_KEY is unset or blank; keeping the existing Fortnite snapshot")
    else:
        try:
            season = fetch_window("season", api_key, http_get=http_get)
            lifetime = fetch_window("lifetime", api_key, http_get=http_get)
            metrics = metrics_from_payloads(season, lifetime)
        except UpdateError as exc:
            _warn(f"{exc}; keeping the existing Fortnite snapshot")
        else:
            if fortnite_stats_equal(fortnite, metrics):
                print("fortnite stats unchanged")
            else:
                fortnite["verified_metrics"] = metrics
                fortnite["as_of_ct"] = format_ct(stamp)
                fortnite["status"] = "active"
                fortnite["source"] = SOURCE
                fortnite["gap_note"] = None
                print("fortnite stats updated")

    # Manual and unavailable games stay verbatim even if a caller mutated copies.
    for index, slug in enumerate(GAME_ORDER):
        if slug == "fortnite":
            continue
        candidate_games[index] = copy.deepcopy(existing_games[index])

    if games_equal(candidate_games, existing_games):
        print("game stats unchanged")
        return "unchanged"

    candidate = {
        "schema_version": document["schema_version"],
        "generated_at_ct": format_ct(stamp),
        "games": candidate_games,
    }
    problems = validate_document(candidate)
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        raise SystemExit("updated data/game-stats.json failed validation")
    write_json_atomic(path, candidate)
    print("wrote data/game-stats.json")
    return "updated"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Refresh Fortnite stats in data/game-stats.json.")
    parser.add_argument("--root", default=".", help="Repository root. Defaults to the working directory.")
    args = parser.parse_args(argv)
    try:
        update_game_stats(Path(args.root))
    except SystemExit as exc:
        if exc.code in (0, None):
            return 0
        if isinstance(exc.code, str):
            print(exc.code, file=sys.stderr)
            return 1
        return int(exc.code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
