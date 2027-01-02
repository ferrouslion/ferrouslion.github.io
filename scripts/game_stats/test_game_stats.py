"""Stdlib tests for Current Games stats. No network."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from scripts.game_stats.update import (
    ACCOUNT_NAME,
    ARMORY_USER_AGENT,
    WOW_PROFILE_URL,
    extract_character_profile_state,
    format_ct,
    metrics_from_armory_state,
    stats_url,
    update_game_stats,
)
from scripts.game_stats.validate import (
    GAME_ORDER,
    STATS_REL,
    load_json,
    validate_document,
    validate_path,
    validate_repository,
)

ROOT = Path(__file__).resolve().parents[2]
# Frozen test-only fixture from commit 1812c6f, matching the tests' fixed clock (NOW).
# Do not sync this fixture to live data.
SEED = Path(__file__).resolve().parent / "fixtures" / "game-stats.json"
CHICAGO = ZoneInfo("America/Chicago")
NOW = datetime(2026, 12, 30, 6, 15, tzinfo=CHICAGO)
API_KEY = "test-fortnite-key-do-not-log"
EPIC_ID = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


def seed_document() -> dict:
    document, errors = load_json(SEED)
    if errors:
        raise AssertionError(errors)
    assert isinstance(document, dict)
    return document


def overall_block(**overrides):
    row = {
        "score": 100,
        "wins": 14,
        "kills": 316,
        "deaths": 60,
        "kd": 5.266,
        "matches": 74,
        "winRate": 18.918,
        "minutesPlayed": 767,
        "lastModified": "2026-12-29T12:11:00Z",
    }
    row.update(overrides)
    return row


def mode_block(**overrides):
    row = {
        "wins": 3,
        "kills": 20,
        "deaths": 5,
        "kd": 3.83,
        "matches": 38,
        "winRate": 7.89,
        "minutesPlayed": 200,
    }
    row.update(overrides)
    return row


def stats_payload(*, time_window: str, account_id: str = EPIC_ID, **overrides) -> dict:
    if time_window == "lifetime":
        overall = overall_block(
            wins=922,
            kills=32815,
            kd=4.16,
            matches=8817,
            winRate=10.457,
            minutesPlayed=79731,
        )
        solo = mode_block(matches=100, wins=10, kd=2.0)
        duo = mode_block(matches=80, wins=8, kd=2.1)
        squad = mode_block(matches=40, wins=4, kd=2.2)
        ltm = mode_block(matches=20, wins=2, kd=2.3)
    else:
        overall = overall_block()
        solo = mode_block(matches=38, wins=3, kd=3.83)
        duo = mode_block(matches=13, wins=0, kd=3.69)
        squad = mode_block(matches=1, wins=0, kd=1.0)
        ltm = mode_block(matches=22, wins=11, kd=12.09)
    payload = {
        "status": 200,
        "data": {
            "account": {"id": account_id, "name": ACCOUNT_NAME},
            "battlePass": {"level": 58, "progress": 67},
            "stats": {
                "all": {
                    "overall": overall,
                    "solo": solo,
                    "duo": duo,
                    "squad": squad,
                    "ltm": ltm,
                }
            },
        },
    }
    payload.update(overrides)
    return payload


def profession(name: str, skill: int, max_skill: int) -> dict:
    return {
        "name": name,
        "tiers": [{"name": name, "skillPoints": skill, "maxSkillPoints": max_skill}],
    }


def armory_state(**overrides) -> dict:
    character = {
        "name": "Egil",
        "surname": "Strongbow",
        "slug": "egil-strongbow",
        "level": 32,
        "region": "us",
        "class": {"name": "Hunter"},
        "faction": {"name": "Horde"},
        "race": {"name": "Windshaper Skyborne"},
        "ruleset": {"name": "Normal"},
        "lastUpdatedTimestamp": {
            "epoch": 1798524813000,
            "iso8601": "2026-12-29T06:13:33Z",
        },
        "specs": [{"active": True, "name": "Beast Mastery", "spentPoints": 23}],
        "pets": [
            {
                "active": True,
                "summoned": True,
                "name": "Aslan",
                "level": 32,
                "family": {"name": "Cat"},
            }
        ],
        "professions": {
            "primaries": [
                profession("Leatherworking", 141, 225),
                profession("Skinning", 224, 300),
            ],
            "secondaries": [
                profession("Cooking", 72, 150),
                profession("Fishing", 1, 75),
                profession("First Aid", 81, 150),
            ],
        },
        "stats": {
            "basic": {
                "primary": [
                    {"enum": "HEALTH", "value": {"type": "WHOLE", "value": 1528}},
                    {"enum": "MANA", "value": {"type": "WHOLE", "value": 1395}},
                    {"enum": "ITEMLEVEL", "value": {"type": "WHOLE"}},
                ],
                "secondary": [
                    {"enum": "ATTACKPOWER", "value": {"type": "WHOLE", "value": 220}},
                ],
            },
            "overview": [
                {"enum": "HEALTH", "value": {"type": "WHOLE", "value": 1528}},
                {"enum": "MANA", "value": {"type": "WHOLE", "value": 1395}},
                {"enum": "AGILITY", "value": {"type": "WHOLE", "value": 127}},
                {"enum": "CRITICALSTRIKE", "value": {"type": "PERCENTAGE", "value": 4.7657003}},
            ],
        },
    }
    character.update(overrides)
    return {"character": character, "summary": {"pets": character["pets"]}}


def armory_html(state: dict | None = None) -> str:
    payload = json.dumps(state if state is not None else armory_state(), separators=(",", ":"))
    return (
        "<!DOCTYPE html><html><body>"
        '<script type="text/javascript" id="character-profile-mount-initial-state">'
        f"var characterProfileInitialState = {payload};"
        "</script></body></html>"
    )


def is_armory_url(url: str) -> bool:
    return "worldofwarcraft.blizzard.com" in url and "egil-strongbow" in url


class FakeHttp:
    def __init__(self, handler) -> None:
        self.handler = handler
        self.calls: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url, headers, timeout):
        self.calls.append((url, dict(headers)))
        result = self.handler(url, headers, timeout)
        if isinstance(result, Exception):
            raise result
        return result


def json_response(payload: dict, status: int = 200) -> tuple[int, bytes]:
    return status, json.dumps(payload).encode("utf-8")


def html_response(html: str, status: int = 200) -> tuple[int, bytes]:
    return status, html.encode("utf-8")


def window_from_url(url: str) -> str:
    if "timeWindow=lifetime" in url:
        return "lifetime"
    return "season"


def seed_armory_handler(url, headers, timeout):
    return html_response(armory_html())


def matching_fortnite_handler(url, headers, timeout):
    window = window_from_url(url)
    payload = stats_payload(time_window=window)
    if window == "season":
        payload["data"]["stats"]["all"]["overall"]["kd"] = 5.27
        payload["data"]["stats"]["all"]["overall"]["winRate"] = 18.9
    else:
        payload["data"]["stats"]["all"]["overall"]["winRate"] = 10.5
    return json_response(payload)


def route_handler(fortnite_handler, armory_handler=seed_armory_handler):
    def handler(url, headers, timeout):
        if is_armory_url(url):
            return armory_handler(url, headers, timeout)
        return fortnite_handler(url, headers, timeout)

    return handler


class SchemaValidationTests(unittest.TestCase):
    def test_seed_file_validates(self) -> None:
        self.assertEqual(validate_repository(ROOT), [])
        document = seed_document()
        self.assertEqual(document["schema_version"], 1)
        self.assertEqual([game["slug"] for game in document["games"]], list(GAME_ORDER))
        encoded = json.dumps(document)
        self.assertNotIn(EPIC_ID, encoded)
        self.assertNotIn("account_id", encoded)
        self.assertIsNone(document["games"][2]["verified_metrics"])
        wow = document["games"][1]
        self.assertEqual(wow["refresh_mode"], "api")
        self.assertEqual(wow["status"], "active")
        self.assertEqual(wow["profile_url"], WOW_PROFILE_URL)
        self.assertIsNone(wow["gap_note"])
        self.assertNotIn("item_level", encoded)
        self.assertNotIn("legacy", encoded)

    def test_rejects_wrong_schema_version(self) -> None:
        document = seed_document()
        document["schema_version"] = 2
        errors = validate_document(document)
        self.assertTrue(any("schema_version" in error for error in errors))

    def test_rejects_wrong_game_order(self) -> None:
        document = seed_document()
        document["games"][0], document["games"][1] = document["games"][1], document["games"][0]
        errors = validate_document(document)
        self.assertTrue(any("slug" in error for error in errors))

    def test_rejects_negative_and_nonfinite_numbers(self) -> None:
        document = seed_document()
        document["games"][0]["verified_metrics"]["season_overall"]["kills"] = -1
        errors = validate_document(document)
        self.assertTrue(any("non-negative" in error for error in errors))
        document = seed_document()
        document["games"][0]["verified_metrics"]["lifetime_overall"]["kd"] = float("inf")
        errors = validate_document(document)
        self.assertTrue(any("finite" in error for error in errors))
        document = seed_document()
        document["games"][1]["verified_metrics"]["combat"]["health"] = -1
        errors = validate_document(document)
        self.assertTrue(any("non-negative" in error for error in errors))

    def test_rejects_raw_epic_account_id_key_and_value(self) -> None:
        document = seed_document()
        document["games"][0]["account_id"] = EPIC_ID
        errors = validate_document(document)
        self.assertTrue(any("Epic account ID" in error for error in errors))
        document = seed_document()
        document["games"][0]["source"] = f"account {EPIC_ID}"
        errors = validate_document(document)
        self.assertTrue(any("Epic account ID" in error for error in errors))

    def test_unavailable_requires_null_metrics(self) -> None:
        document = seed_document()
        document["games"][2]["verified_metrics"] = {"playtime_hours": 0}
        errors = validate_document(document)
        self.assertTrue(any("null" in error for error in errors))

    def test_rejects_http_armory_url_and_omitted_fields(self) -> None:
        document = seed_document()
        document["games"][1]["profile_url"] = (
            "http://worldofwarcraft.blizzard.com/en-us/forever/us/armory/character/egil-strongbow"
        )
        errors = validate_document(document)
        self.assertTrue(any("profile_url" in error for error in errors))
        document = seed_document()
        document["games"][1]["verified_metrics"]["item_level"] = 0
        errors = validate_document(document)
        self.assertTrue(any("item_level" in error or "omitted" in error for error in errors))
        document = seed_document()
        document["games"][1]["verified_metrics"]["legacy_tree_points"] = 12
        errors = validate_document(document)
        self.assertTrue(any("legacy_tree_points" in error or "omitted" in error for error in errors))

    def test_missing_file_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            errors = validate_path(Path(tmp) / STATS_REL)
            self.assertTrue(errors)


class ArmoryParseTests(unittest.TestCase):
    def test_extracts_character_profile_initial_state(self) -> None:
        html = armory_html()
        state = extract_character_profile_state(html)
        metrics, stamp = metrics_from_armory_state(state)
        self.assertEqual(metrics["character"]["name"], "Egil Strongbow")
        self.assertEqual(metrics["character"]["level"], 32)
        self.assertEqual(metrics["active_spec"]["name"], "Beast Mastery")
        self.assertEqual(metrics["active_spec"]["points_spent"], 23)
        self.assertEqual(metrics["active_pet"]["name"], "Aslan")
        self.assertEqual(metrics["active_pet"]["family"], "Cat")
        self.assertEqual(metrics["primary_professions"][0]["skill"], 141)
        self.assertEqual(
            [row["name"] for row in metrics["secondary_professions"]],
            ["First Aid", "Cooking", "Fishing"],
        )
        self.assertEqual(metrics["combat"]["health"], 1528)
        self.assertEqual(metrics["combat"]["crit_percent"], 5)
        self.assertNotIn("item_level", metrics)
        self.assertNotIn("legacy", json.dumps(metrics))
        self.assertEqual(format_ct(stamp), "Dec 29, 2026, 12:13 AM CT")

    def test_rejects_missing_or_malformed_state(self) -> None:
        with self.assertRaises(Exception):
            extract_character_profile_state("<html><body>no state</body></html>")
        with self.assertRaises(Exception):
            extract_character_profile_state(
                "<script>var characterProfileInitialState = {not-json</script>"
            )


class UpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="game-stats-"))
        dest = self.root / STATS_REL
        dest.parent.mkdir(parents=True)
        shutil.copyfile(SEED, dest)
        self.path = dest
        self.before = self.path.read_text(encoding="utf-8")
        self.seed = seed_document()

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def current(self) -> dict:
        document, errors = load_json(self.path)
        self.assertEqual(errors, [])
        assert isinstance(document, dict)
        return document

    def test_valid_season_and_lifetime_update(self) -> None:
        def handler(url, headers, timeout):
            self.assertEqual(headers.get("Authorization"), API_KEY)
            window = window_from_url(url)
            payload = stats_payload(time_window=window)
            if window == "season":
                payload["data"]["battlePass"] = {"level": 59, "progress": 12}
                payload["data"]["stats"]["all"]["overall"] = overall_block(
                    matches=80, wins=16, kills=330, kd=5.5, winRate=20.0, minutesPlayed=800
                )
            return json_response(payload)

        http = FakeHttp(route_handler(handler))
        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=http,
        )
        self.assertEqual(result, "updated")
        fortnite_calls = [call for call in http.calls if not is_armory_url(call[0])]
        self.assertEqual(len(fortnite_calls), 2)
        self.assertEqual(fortnite_calls[0][0], stats_url("season"))
        self.assertEqual(fortnite_calls[1][0], stats_url("lifetime"))
        document = self.current()
        self.assertEqual(validate_document(document), [])
        fortnite = document["games"][0]
        self.assertEqual(fortnite["as_of_ct"], format_ct(NOW))
        self.assertEqual(document["generated_at_ct"], format_ct(NOW))
        metrics = fortnite["verified_metrics"]
        self.assertEqual(metrics["battle_pass"]["level"], 59)
        self.assertEqual(metrics["battle_pass"]["next_level"], 60)
        self.assertEqual(metrics["season_overall"]["matches"], 80)
        self.assertEqual(metrics["season_overall"]["win_rate"], 20.0)
        self.assertEqual(metrics["lifetime_overall"]["matches"], 8817)
        encoded = self.path.read_text(encoding="utf-8")
        self.assertNotIn(EPIC_ID, encoded)
        self.assertNotIn("account", encoded)
        self.assertEqual(document["games"][1], self.seed["games"][1])
        self.assertEqual(document["games"][2], self.seed["games"][2])
        self.assertEqual(document["games"][3], self.seed["games"][3])

    def test_valid_armory_html_update(self) -> None:
        def armory(url, headers, timeout):
            self.assertEqual(headers.get("User-Agent"), ARMORY_USER_AGENT)
            self.assertEqual(url, WOW_PROFILE_URL)
            state = armory_state(level=33)
            state["character"]["lastUpdatedTimestamp"] = {
                "epoch": 1798611213000,
                "iso8601": "2026-12-30T06:13:33Z",
            }
            return html_response(armory_html(state))

        http = FakeHttp(route_handler(matching_fortnite_handler, armory))
        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=http,
        )
        self.assertEqual(result, "updated")
        document = self.current()
        self.assertEqual(validate_document(document), [])
        wow = document["games"][1]
        self.assertEqual(wow["verified_metrics"]["character"]["level"], 33)
        self.assertEqual(wow["as_of_ct"], "Dec 30, 2026, 12:13 AM CT")
        self.assertEqual(wow["status"], "active")
        self.assertEqual(wow["refresh_mode"], "api")
        self.assertEqual(wow["profile_url"], WOW_PROFILE_URL)
        self.assertIsNone(wow["gap_note"])
        self.assertEqual(document["games"][0], self.seed["games"][0])
        self.assertEqual(document["games"][2], self.seed["games"][2])
        self.assertEqual(document["games"][3], self.seed["games"][3])
        encoded = json.dumps(wow["verified_metrics"])
        self.assertNotIn("item_level", encoded)
        self.assertNotIn("legacy", encoded)
        self.assertNotIn("achievements", encoded)

    def test_missing_secret_preserves_fortnite_and_still_refreshes_wow(self) -> None:
        def armory(url, headers, timeout):
            return html_response(armory_html(armory_state(level=34)))

        def fortnite(url, headers, timeout):
            raise AssertionError("Fortnite should not be fetched without a key")

        http = FakeHttp(route_handler(fortnite, armory))
        result = update_game_stats(self.root, env={}, now=NOW, http_get=http)
        self.assertEqual(result, "updated")
        self.assertTrue(all(is_armory_url(url) for url, _headers in http.calls))
        document = self.current()
        self.assertEqual(document["games"][0], self.seed["games"][0])
        self.assertEqual(document["games"][0]["as_of_ct"], "Dec 29, 2026, 6:11 AM CT")
        self.assertEqual(document["games"][1]["verified_metrics"]["character"]["level"], 34)
        self.assertEqual(document["games"][2], self.seed["games"][2])
        self.assertEqual(document["games"][3], self.seed["games"][3])

    def test_blank_secret_preserves_fortnite(self) -> None:
        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": "   "},
            now=NOW,
            http_get=FakeHttp(route_handler(lambda *args: (_ for _ in ()).throw(AssertionError("no fetch")))),
        )
        self.assertEqual(result, "unchanged")
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.before)

    def test_http_error_fallback(self) -> None:
        http = FakeHttp(lambda url, headers, timeout: (503, b"unavailable"))
        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=http,
        )
        self.assertEqual(result, "unchanged")
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.before)
        self.assertEqual(self.current()["games"][0], self.seed["games"][0])
        self.assertEqual(self.current()["games"][1], self.seed["games"][1])

    def test_timeout_fallback(self) -> None:
        http = FakeHttp(lambda url, headers, timeout: TimeoutError("timed out"))
        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=http,
        )
        self.assertEqual(result, "unchanged")
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.before)

    def test_armory_http_and_timeout_fallback(self) -> None:
        def armory_http(url, headers, timeout):
            return 503, b"unavailable"

        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=FakeHttp(route_handler(matching_fortnite_handler, armory_http)),
        )
        self.assertEqual(result, "unchanged")
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.before)
        self.assertEqual(self.current()["games"][1]["as_of_ct"], "Dec 29, 2026, 12:13 AM CT")
        self.assertEqual(self.current()["games"][1]["verified_metrics"]["character"]["level"], 32)

        def armory_timeout(url, headers, timeout):
            raise TimeoutError("timed out")

        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=FakeHttp(route_handler(matching_fortnite_handler, armory_timeout)),
        )
        self.assertEqual(result, "unchanged")
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.before)

    def test_malformed_payload_fallback(self) -> None:
        def handler(url, headers, timeout):
            return 200, b"{not-json"

        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=FakeHttp(route_handler(handler)),
        )
        self.assertEqual(result, "unchanged")
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.before)

        def missing_fields(url, headers, timeout):
            payload = stats_payload(time_window=window_from_url(url))
            del payload["data"]["stats"]["all"]["overall"]["kills"]
            return json_response(payload)

        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=FakeHttp(route_handler(missing_fields)),
        )
        self.assertEqual(result, "unchanged")
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.before)
        self.assertEqual(self.current()["games"][0]["verified_metrics"]["season_overall"]["kills"], 316)

    def test_malformed_armory_html_fallback(self) -> None:
        def missing_state(url, headers, timeout):
            return html_response("<html><body>Armory shell</body></html>")

        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=FakeHttp(route_handler(matching_fortnite_handler, missing_state)),
        )
        self.assertEqual(result, "unchanged")
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.before)

        def bad_json(url, headers, timeout):
            return html_response(
                "<script>var characterProfileInitialState = {nope</script>"
            )

        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=FakeHttp(route_handler(matching_fortnite_handler, bad_json)),
        )
        self.assertEqual(result, "unchanged")
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.before)
        self.assertEqual(self.current()["games"][1], self.seed["games"][1])

        def missing_health(url, headers, timeout):
            state = armory_state()
            state["character"]["stats"]["basic"]["primary"] = [
                {"enum": "MANA", "value": {"type": "WHOLE", "value": 1395}}
            ]
            return html_response(armory_html(state))

        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=FakeHttp(route_handler(matching_fortnite_handler, missing_health)),
        )
        self.assertEqual(result, "unchanged")
        self.assertEqual(self.current()["games"][1]["verified_metrics"]["combat"]["health"], 1528)

    def test_fortnite_failure_does_not_block_wow(self) -> None:
        def fortnite(url, headers, timeout):
            return 503, b"unavailable"

        def armory(url, headers, timeout):
            return html_response(armory_html(armory_state(level=35)))

        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=FakeHttp(route_handler(fortnite, armory)),
        )
        self.assertEqual(result, "updated")
        document = self.current()
        self.assertEqual(document["games"][0], self.seed["games"][0])
        self.assertEqual(document["games"][1]["verified_metrics"]["character"]["level"], 35)
        self.assertEqual(document["games"][2], self.seed["games"][2])
        self.assertEqual(document["games"][3], self.seed["games"][3])

    def test_wow_failure_does_not_block_fortnite(self) -> None:
        def fortnite(url, headers, timeout):
            payload = stats_payload(time_window=window_from_url(url))
            payload["data"]["battlePass"] = {"level": 62, "progress": 8}
            return json_response(payload)

        def armory(url, headers, timeout):
            return 500, b"nope"

        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=FakeHttp(route_handler(fortnite, armory)),
        )
        self.assertEqual(result, "updated")
        document = self.current()
        self.assertEqual(document["games"][0]["verified_metrics"]["battle_pass"]["level"], 62)
        self.assertEqual(document["games"][1], self.seed["games"][1])
        self.assertEqual(document["games"][2], self.seed["games"][2])
        self.assertEqual(document["games"][3], self.seed["games"][3])

    def test_diff_gate_identical_stats(self) -> None:
        before_mtime = self.path.stat().st_mtime_ns
        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=FakeHttp(route_handler(matching_fortnite_handler)),
        )
        self.assertEqual(result, "unchanged")
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.before)
        self.assertEqual(self.path.stat().st_mtime_ns, before_mtime)
        self.assertEqual(self.current()["generated_at_ct"], "Dec 29, 2026, 6:11 AM CT")
        self.assertEqual(self.current()["games"][0]["as_of_ct"], "Dec 29, 2026, 6:11 AM CT")
        self.assertEqual(self.current()["games"][1]["as_of_ct"], "Dec 29, 2026, 12:13 AM CT")

    def test_repeated_armory_failure_does_not_churn(self) -> None:
        def armory(url, headers, timeout):
            return 503, b"unavailable"

        http = FakeHttp(route_handler(matching_fortnite_handler, armory))
        first = update_game_stats(
            self.root, env={"FORTNITE_API_KEY": API_KEY}, now=NOW, http_get=http
        )
        second = update_game_stats(
            self.root, env={"FORTNITE_API_KEY": API_KEY}, now=NOW, http_get=http
        )
        self.assertEqual(first, "unchanged")
        self.assertEqual(second, "unchanged")
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.before)
        self.assertEqual(self.current()["games"][1]["status"], "active")

    def test_preserves_manual_and_unavailable_games(self) -> None:
        def handler(url, headers, timeout):
            window = window_from_url(url)
            payload = stats_payload(time_window=window)
            if window == "season":
                payload["data"]["battlePass"] = {"level": 60, "progress": 1}
            return json_response(payload)

        update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=FakeHttp(route_handler(handler)),
        )
        document = self.current()
        self.assertEqual(document["games"][2], self.seed["games"][2])
        self.assertEqual(document["games"][3], self.seed["games"][3])
        self.assertIsNone(document["games"][2]["verified_metrics"])
        self.assertNotEqual(document["games"][2]["verified_metrics"], 0)
        self.assertEqual(document["games"][2]["status"], "unavailable")
        self.assertEqual(document["games"][3]["status"], "manual_snapshot")
        self.assertEqual(
            document["games"][3]["verified_metrics"]["achievements"],
            "16 of 23 unlocked (70% completion; 7 remaining)",
        )

    def test_excludes_raw_epic_account_id(self) -> None:
        def changing(url, headers, timeout):
            payload = stats_payload(time_window=window_from_url(url), account_id=EPIC_ID)
            payload["data"]["battlePass"] = {"level": 61, "progress": 4}
            return json_response(payload)

        update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=FakeHttp(route_handler(changing)),
        )
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn(EPIC_ID, text)
        self.assertNotIn("account_id", text)
        self.assertNotIn('"id"', text)
        document = self.current()
        self.assertEqual(validate_document(document), [])

    def test_lifetime_failure_preserves_snapshot(self) -> None:
        def handler(url, headers, timeout):
            if window_from_url(url) == "lifetime":
                return 500, b"nope"
            payload = stats_payload(time_window="season")
            payload["data"]["battlePass"] = {"level": 70, "progress": 1}
            return json_response(payload)

        result = update_game_stats(
            self.root,
            env={"FORTNITE_API_KEY": API_KEY},
            now=NOW,
            http_get=FakeHttp(route_handler(handler)),
        )
        self.assertEqual(result, "unchanged")
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.before)


class FormatTests(unittest.TestCase):
    def test_format_ct_matches_seed_style(self) -> None:
        stamp = datetime(2026, 12, 29, 6, 11, tzinfo=CHICAGO)
        self.assertEqual(format_ct(stamp), "Dec 29, 2026, 6:11 AM CT")
        armory = datetime(2026, 12, 29, 0, 13, tzinfo=CHICAGO)
        self.assertEqual(format_ct(armory), "Dec 29, 2026, 12:13 AM CT")


if __name__ == "__main__":
    unittest.main()
