"""Validate ``data/game-stats.json``. Nothing in this module opens a socket.

The document holds four Current Games cards in a fixed order. Numbers must be
finite and non-negative. Raw Epic account IDs are rejected. Unavailable games
must keep ``verified_metrics`` null so the page never stores a stand-in zero.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

SCHEMA_VERSION = 1
STATS_REL = "data/game-stats.json"
MAX_BYTES = 256 * 1024
MAX_STRING = 500

GAME_ORDER = ("fortnite", "wow-forever", "enshrouded", "ff1-pixel-remaster")
GAME_TITLES = {
    "fortnite": "Fortnite",
    "wow-forever": "World of Warcraft: Forever",
    "enshrouded": "Enshrouded",
    "ff1-pixel-remaster": "Final Fantasy I (Pixel Remaster)",
}
GAME_REFRESH = {
    "fortnite": "api",
    "wow-forever": "manual",
    "enshrouded": "none",
    "ff1-pixel-remaster": "manual",
}
STATUSES = frozenset({"active", "stale", "manual_snapshot", "unavailable"})
REFRESH_MODES = frozenset({"api", "manual", "none"})
MODE_ORDER = ("solo", "duo", "squad", "ltm")
MODE_LABELS = {"solo": "Solo", "duo": "Duo", "squad": "Squad", "ltm": "LTM"}

TOP_LEVEL_KEYS = frozenset({"schema_version", "generated_at_ct", "games"})
GAME_KEYS = frozenset(
    {
        "slug",
        "title",
        "platform",
        "status",
        "refresh_mode",
        "as_of_ct",
        "source",
        "verified_metrics",
        "gap_note",
        "status_display",
    }
)
REQUIRED_GAME_KEYS = GAME_KEYS - {"status_display"}

FORTNITE_METRIC_KEYS = frozenset(
    {"battle_pass", "season_overall", "season_modes", "lifetime_overall"}
)
BATTLE_PASS_KEYS = frozenset({"level", "progress_percent", "next_level"})
OVERALL_KEYS = frozenset({"matches", "wins", "win_rate", "kills", "kd", "minutes_played"})
MODE_KEYS = frozenset({"mode", "label", "matches", "wins", "kd"})
WOW_METRIC_KEYS = frozenset({"character", "level", "profession"})
FF1_METRIC_KEYS = frozenset({"achievements", "time_played"})

_EPIC_ID_RE = re.compile(r"^[0-9a-fA-F]{32}$", re.ASCII)
_EPIC_ID_IN_TEXT_RE = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{32}(?![0-9a-fA-F])", re.ASCII)
_FORBIDDEN_KEYS = frozenset(
    {
        "account_id",
        "accountid",
        "account-id",
        "epic_id",
        "epicid",
        "epic-id",
        "epic_account_id",
        "epicaccountid",
    }
)
_SCRIPT_CLOSE_RE = re.compile(r"<\s*/\s*script", re.IGNORECASE)


def _pointer(parts: list[object]) -> str:
    if not parts:
        return "/"
    escaped = []
    for part in parts:
        escaped.append(str(part).replace("~", "~0").replace("/", "~1"))
    return "/" + "/".join(escaped)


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


def _string_problem(value: object, pointer: str, *, allow_empty: bool = False) -> str | None:
    if not isinstance(value, str):
        return f"{pointer}: must be a string"
    if not allow_empty:
        text = value.strip()
        if not text:
            return f"{pointer}: is empty"
        if text != value:
            return f"{pointer}: must not have leading or trailing whitespace"
    if len(value) > MAX_STRING:
        return f"{pointer}: is longer than {MAX_STRING} characters"
    if any(ord(ch) < 32 for ch in value):
        return f"{pointer}: contains a control character"
    if _SCRIPT_CLOSE_RE.search(value):
        return f"{pointer}: cannot contain a closing script tag"
    return None


def _number_problem(value: object, pointer: str, *, integer: bool = False) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"{pointer}: must be a number"
    if isinstance(value, float) and not math.isfinite(value):
        return f"{pointer}: must be a finite number"
    if value < 0:
        return f"{pointer}: must be non-negative"
    if integer and not isinstance(value, int):
        if not (isinstance(value, float) and value.is_integer()):
            return f"{pointer}: must be an integer"
    return None


def _collect_epic_ids(value: object, parts: list[object], errors: list[str]) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key)
            folded = key_text.replace("_", "").replace("-", "").lower()
            pointer = _pointer(parts + [key])
            if key_text.lower() in _FORBIDDEN_KEYS or folded in {
                "accountid",
                "epicid",
                "epicaccountid",
            }:
                errors.append(f"{pointer}: raw Epic account ID keys are not allowed")
            if _EPIC_ID_RE.fullmatch(key_text):
                errors.append(f"{pointer}: raw Epic account ID keys are not allowed")
            _collect_epic_ids(child, parts + [key], errors)
        return
    if isinstance(value, list):
        for index, child in enumerate(value):
            _collect_epic_ids(child, parts + [index], errors)
        return
    if isinstance(value, str) and _EPIC_ID_IN_TEXT_RE.search(value):
        errors.append(f"{_pointer(parts)}: raw Epic account ID values are not allowed")


def _unknown_keys(document: dict, allowed: frozenset[str], pointer: str) -> list[str]:
    extra = sorted(str(key) for key in document.keys() if key not in allowed)
    return [f"{pointer}: unknown field {key}" for key in extra]


def _require_keys(document: dict, required: frozenset[str] | set[str], pointer: str) -> list[str]:
    missing = sorted(key for key in required if key not in document)
    prefix = pointer if pointer != "/" else ""
    return [f"{prefix}/{key}: is required" if prefix else f"/{key}: is required" for key in missing]


def _validate_overall(value: object, pointer: str) -> list[str]:
    if not isinstance(value, dict):
        return [f"{pointer}: must be an object"]
    errors = _unknown_keys(value, OVERALL_KEYS, pointer)
    errors.extend(_require_keys(value, OVERALL_KEYS, pointer))
    for key in ("matches", "wins", "kills", "minutes_played"):
        if key in value:
            problem = _number_problem(value[key], f"{pointer}/{key}", integer=True)
            if problem:
                errors.append(problem)
    for key in ("win_rate", "kd"):
        if key in value:
            problem = _number_problem(value[key], f"{pointer}/{key}")
            if problem:
                errors.append(problem)
    matches = value.get("matches")
    wins = value.get("wins")
    if (
        isinstance(matches, (int, float))
        and isinstance(wins, (int, float))
        and not isinstance(matches, bool)
        and not isinstance(wins, bool)
        and wins > matches
    ):
        errors.append(f"{pointer}/wins: cannot exceed matches")
    win_rate = value.get("win_rate")
    if isinstance(win_rate, (int, float)) and not isinstance(win_rate, bool) and win_rate > 100:
        errors.append(f"{pointer}/win_rate: cannot exceed 100")
    return errors


def _validate_mode(value: object, pointer: str, expected_mode: str) -> list[str]:
    if not isinstance(value, dict):
        return [f"{pointer}: must be an object"]
    errors = _unknown_keys(value, MODE_KEYS, pointer)
    errors.extend(_require_keys(value, MODE_KEYS, pointer))
    if value.get("mode") != expected_mode:
        errors.append(f"{pointer}/mode: must be {expected_mode}")
    if value.get("label") != MODE_LABELS[expected_mode]:
        errors.append(f"{pointer}/label: must be {MODE_LABELS[expected_mode]}")
    for key in ("matches", "wins"):
        if key in value:
            problem = _number_problem(value[key], f"{pointer}/{key}", integer=True)
            if problem:
                errors.append(problem)
    if "kd" in value:
        problem = _number_problem(value["kd"], f"{pointer}/kd")
        if problem:
            errors.append(problem)
    matches = value.get("matches")
    wins = value.get("wins")
    if (
        isinstance(matches, (int, float))
        and isinstance(wins, (int, float))
        and not isinstance(matches, bool)
        and not isinstance(wins, bool)
        and wins > matches
    ):
        errors.append(f"{pointer}/wins: cannot exceed matches")
    return errors


def _validate_fortnite_metrics(value: object, pointer: str) -> list[str]:
    if not isinstance(value, dict):
        return [f"{pointer}: must be an object"]
    errors = _unknown_keys(value, FORTNITE_METRIC_KEYS, pointer)
    errors.extend(_require_keys(value, FORTNITE_METRIC_KEYS, pointer))
    battle = value.get("battle_pass")
    battle_pointer = f"{pointer}/battle_pass"
    if not isinstance(battle, dict):
        errors.append(f"{battle_pointer}: must be an object")
    else:
        errors.extend(_unknown_keys(battle, BATTLE_PASS_KEYS, battle_pointer))
        errors.extend(_require_keys(battle, BATTLE_PASS_KEYS, battle_pointer))
        for key in ("level", "progress_percent", "next_level"):
            if key in battle:
                problem = _number_problem(battle[key], f"{battle_pointer}/{key}", integer=True)
                if problem:
                    errors.append(problem)
        progress = battle.get("progress_percent")
        if isinstance(progress, (int, float)) and not isinstance(progress, bool) and progress > 100:
            errors.append(f"{battle_pointer}/progress_percent: cannot exceed 100")
        level = battle.get("level")
        next_level = battle.get("next_level")
        if (
            isinstance(level, (int, float))
            and isinstance(next_level, (int, float))
            and not isinstance(level, bool)
            and not isinstance(next_level, bool)
            and next_level != level + 1
        ):
            errors.append(f"{battle_pointer}/next_level: must be level + 1")
    if "season_overall" in value:
        errors.extend(_validate_overall(value["season_overall"], f"{pointer}/season_overall"))
    if "lifetime_overall" in value:
        errors.extend(_validate_overall(value["lifetime_overall"], f"{pointer}/lifetime_overall"))
    modes = value.get("season_modes")
    modes_pointer = f"{pointer}/season_modes"
    if not isinstance(modes, list):
        errors.append(f"{modes_pointer}: must be an array")
    elif len(modes) != 4:
        errors.append(f"{modes_pointer}: must contain Solo, Duo, Squad, and LTM in that order")
    else:
        for index, mode in enumerate(MODE_ORDER):
            errors.extend(_validate_mode(modes[index], f"{modes_pointer}/{index}", mode))
    return errors


def _validate_wow_metrics(value: object, pointer: str) -> list[str]:
    if not isinstance(value, dict):
        return [f"{pointer}: must be an object"]
    errors = _unknown_keys(value, WOW_METRIC_KEYS, pointer)
    errors.extend(_require_keys(value, WOW_METRIC_KEYS, pointer))
    if "character" in value:
        problem = _string_problem(value["character"], f"{pointer}/character")
        if problem:
            errors.append(problem)
    if "profession" in value:
        problem = _string_problem(value["profession"], f"{pointer}/profession")
        if problem:
            errors.append(problem)
    if "level" in value:
        problem = _number_problem(value["level"], f"{pointer}/level", integer=True)
        if problem:
            errors.append(problem)
    return errors


def _validate_ff1_metrics(value: object, pointer: str) -> list[str]:
    if not isinstance(value, dict):
        return [f"{pointer}: must be an object"]
    errors = _unknown_keys(value, FF1_METRIC_KEYS, pointer)
    errors.extend(_require_keys(value, FF1_METRIC_KEYS, pointer))
    for key in ("achievements", "time_played"):
        if key in value:
            problem = _string_problem(value[key], f"{pointer}/{key}")
            if problem:
                errors.append(problem)
    return errors


def _validate_game(game: object, index: int) -> list[str]:
    pointer = f"/games/{index}"
    if not isinstance(game, dict):
        return [f"{pointer}: must be an object"]
    errors = _unknown_keys(game, GAME_KEYS, pointer)
    errors.extend(_require_keys(game, REQUIRED_GAME_KEYS, pointer))
    expected_slug = GAME_ORDER[index]
    slug = game.get("slug")
    if slug != expected_slug:
        errors.append(f"{pointer}/slug: must be {expected_slug}")
    if "title" in game:
        problem = _string_problem(game["title"], f"{pointer}/title")
        if problem:
            errors.append(problem)
        elif game["title"] != GAME_TITLES[expected_slug]:
            errors.append(f"{pointer}/title: must be {GAME_TITLES[expected_slug]}")
    for key in ("platform", "as_of_ct", "source"):
        if key in game:
            problem = _string_problem(game[key], f"{pointer}/{key}")
            if problem:
                errors.append(problem)
    status = game.get("status")
    if "status" in game and status not in STATUSES:
        errors.append(f"{pointer}/status: must be active, stale, manual_snapshot, or unavailable")
    refresh = game.get("refresh_mode")
    if "refresh_mode" in game and refresh not in REFRESH_MODES:
        errors.append(f"{pointer}/refresh_mode: must be api, manual, or none")
    elif refresh != GAME_REFRESH[expected_slug]:
        errors.append(f"{pointer}/refresh_mode: must be {GAME_REFRESH[expected_slug]}")
    gap = game.get("gap_note")
    if "gap_note" in game and gap is not None:
        problem = _string_problem(gap, f"{pointer}/gap_note")
        if problem:
            errors.append(problem)
    if "status_display" in game:
        problem = _string_problem(game["status_display"], f"{pointer}/status_display")
        if problem:
            errors.append(problem)

    metrics = game.get("verified_metrics")
    metrics_pointer = f"{pointer}/verified_metrics"
    if expected_slug == "enshrouded" or status == "unavailable":
        if metrics is not None:
            errors.append(f"{metrics_pointer}: unavailable games must use null")
        if expected_slug == "enshrouded":
            if status != "unavailable":
                errors.append(f"{pointer}/status: must be unavailable")
            display = game.get("status_display")
            if not isinstance(display, str) or not display.strip():
                errors.append(f"{pointer}/status_display: is required for unavailable games")
            if gap is None:
                errors.append(f"{pointer}/gap_note: is required for unavailable games")
    elif expected_slug == "fortnite":
        if status not in {"active", "stale"}:
            errors.append(f"{pointer}/status: must be active or stale")
        errors.extend(_validate_fortnite_metrics(metrics, metrics_pointer))
    elif expected_slug == "wow-forever":
        if status != "manual_snapshot":
            errors.append(f"{pointer}/status: must be manual_snapshot")
        errors.extend(_validate_wow_metrics(metrics, metrics_pointer))
        if gap is None:
            errors.append(f"{pointer}/gap_note: is required")
    elif expected_slug == "ff1-pixel-remaster":
        if status != "manual_snapshot":
            errors.append(f"{pointer}/status: must be manual_snapshot")
        errors.extend(_validate_ff1_metrics(metrics, metrics_pointer))
        if gap is None:
            errors.append(f"{pointer}/gap_note: is required")
    return errors


def validate_document(document: object) -> list[str]:
    if not isinstance(document, dict):
        return ["/: must be an object"]
    errors = _unknown_keys(document, TOP_LEVEL_KEYS, "/")
    errors.extend(_require_keys(document, TOP_LEVEL_KEYS, "/"))
    version = document.get("schema_version")
    if "schema_version" in document and version != SCHEMA_VERSION:
        errors.append("/schema_version: must be 1")
    if "generated_at_ct" in document:
        problem = _string_problem(document["generated_at_ct"], "/generated_at_ct")
        if problem:
            errors.append(problem)
    games = document.get("games")
    if "games" in document:
        if not isinstance(games, list):
            errors.append("/games: must be an array")
        elif len(games) != 4:
            errors.append("/games: must contain fortnite, wow-forever, enshrouded, and ff1-pixel-remaster in that order")
        else:
            for index, game in enumerate(games):
                errors.extend(_validate_game(game, index))
    _collect_epic_ids(document, [], errors)
    return errors


def validate_path(path: Path) -> list[str]:
    document, errors = load_json(path)
    if errors:
        return errors
    return validate_document(document)


def validate_repository(root: Path) -> list[str]:
    return validate_path(root / STATS_REL)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate data/game-stats.json.")
    parser.add_argument("--root", default=".", help="Repository root. Defaults to the working directory.")
    args = parser.parse_args(argv)
    root = Path(args.root)
    path = root / STATS_REL
    errors = validate_path(path)
    if errors:
        for problem in errors:
            print(problem, file=sys.stderr)
        return 1
    print(f"{STATS_REL}: 4 games")
    print("game stats OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
