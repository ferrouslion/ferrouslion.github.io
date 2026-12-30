"""Stdlib tests for the Arena catalog. No network."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from scripts.arena_catalog.fetch import (
    FetchError,
    map_twitch_video,
    map_youtube_video,
    normalize_twitch_thumbnail,
    parse_twitch_duration,
    parse_youtube_duration,
    twitch_document,
    youtube_document,
    youtube_kind,
)
from scripts.arena_catalog.publish import (
    PublishError,
    fresh_branch_name,
    is_refresh_branch,
    publish,
)
from scripts.arena_catalog.redact import redact
from scripts.arena_catalog.render_static import (
    STATIC_LIMIT,
    apply_schedule_state,
    check_static_cards,
    format_catalog_date,
    render_arena_html,
    write_arena_html,
)
from scripts.arena_catalog.update import update_catalogs
from scripts.arena_catalog.validate import validate_document, validate_repository

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 16, 20, 35, tzinfo=timezone.utc)
SECRET = "youtube-key-do-not-log"
TWITCH_ID = "twitch-client-id-value"
TWITCH_SECRET = "twitch-client-secret-value"


class FakeHttp:
    def __init__(self, handler) -> None:
        self.handler = handler
        self.calls: list[tuple[str, str, object]] = []

    def request_json(self, url, *, method="GET", headers=None, body=None):
        self.calls.append((url, method, body))
        result = self.handler(url, method, headers or {}, body)
        if isinstance(result, Exception):
            raise result
        return result


def twitch_video(video_id="2932822430", **overrides):
    row = {
        "id": video_id,
        "title": "Treasure Hunt Wednesday",
        "published_at": "2026-11-18T22:54:52Z",
        "type": "archive",
        "duration": "1h5m38s",
        "thumbnail_url": "https://static-cdn.jtvnw.net/thumb/thumb0-%{width}x%{height}.jpg",
        "url": f"https://www.twitch.tv/videos/{video_id}",
    }
    row.update(overrides)
    return row


def youtube_video(video_id="C5P8h7Rx11I", **overrides):
    snippet = {
        "title": "A short clip",
        "publishedAt": "2026-10-31T19:21:52Z",
        "description": "",
        "liveBroadcastContent": "none",
    }
    snippet.update(overrides.pop("snippet", {}))
    row = {
        "id": video_id,
        "snippet": snippet,
        "contentDetails": {"duration": overrides.pop("duration", "PT30S")},
        "status": {"privacyStatus": overrides.pop("privacy", "public")},
        "liveStreamingDetails": overrides.pop("live", {}),
    }
    row.update(overrides)
    return row


class DurationTests(unittest.TestCase):
    def test_twitch_duration(self) -> None:
        self.assertEqual(parse_twitch_duration("1h2m3s"), 3723)
        self.assertEqual(parse_twitch_duration("45s"), 45)
        self.assertEqual(parse_twitch_duration("3m"), 180)
        self.assertEqual(parse_twitch_duration("4h"), 14400)
        self.assertIsNone(parse_twitch_duration(""))
        self.assertIsNone(parse_twitch_duration("1h2m3s4s"))
        self.assertIsNone(parse_twitch_duration(None))

    def test_youtube_duration(self) -> None:
        self.assertEqual(parse_youtube_duration("PT45S"), 45)
        self.assertEqual(parse_youtube_duration("PT1H2M3S"), 3723)
        self.assertEqual(parse_youtube_duration("PT2M1S"), 121)
        self.assertEqual(parse_youtube_duration("P0D"), 0)
        self.assertIsNone(parse_youtube_duration("PT"))
        self.assertIsNone(parse_youtube_duration(""))

    def test_thumbnail_placeholders_and_empty(self) -> None:
        self.assertEqual(
            normalize_twitch_thumbnail(
                "https://static-cdn.jtvnw.net/thumb/thumb0-%{width}x%{height}.jpg"
            ),
            "https://static-cdn.jtvnw.net/thumb/thumb0-640x360.jpg",
        )
        self.assertEqual(
            normalize_twitch_thumbnail("https://cdn.example/still%20frame.jpg"),
            "https://cdn.example/still%20frame.jpg",
        )
        self.assertIsNone(normalize_twitch_thumbnail(""))
        self.assertIsNone(normalize_twitch_thumbnail(None))
        self.assertIsNone(normalize_twitch_thumbnail("https://cdn.example/%{foo}.jpg"))


class MapTests(unittest.TestCase):
    def test_twitch_archive_maps_shape(self) -> None:
        item = map_twitch_video(twitch_video())
        self.assertIsNotNone(item)
        assert item is not None
        self.assertEqual(item["kind"], "archive")
        self.assertEqual(item["watchUrl"], "https://www.twitch.tv/videos/2932822430")
        self.assertEqual(item["durationSeconds"], 3938)
        self.assertIn("640x360", item["thumbnailUrl"])
        blank = twitch_video(thumbnail_url="")
        mapped = map_twitch_video(blank)
        assert mapped is not None
        self.assertIsNone(mapped["thumbnailUrl"])

    def test_youtube_rules(self) -> None:
        short = map_youtube_video(youtube_video())
        assert short is not None
        self.assertEqual(short["kind"], "short")
        self.assertEqual(short["watchUrl"], "https://www.youtube.com/shorts/C5P8h7Rx11I")
        regular = map_youtube_video(
            youtube_video("tDQD_xqezgQ", duration="PT2M1S", snippet={"title": "Horizon Forbidden West is beautiful!"})
        )
        assert regular is not None
        self.assertEqual(regular["kind"], "video")
        self.assertEqual(regular["watchUrl"], "https://www.youtube.com/watch?v=tDQD_xqezgQ")
        tagged = map_youtube_video(
            youtube_video(duration="PT1M30S", snippet={"title": "Clip", "description": "see #Shorts"})
        )
        assert tagged is not None
        self.assertEqual(tagged["kind"], "short")
        long_tag = map_youtube_video(
            youtube_video(duration="PT3M1S", snippet={"title": "Long #shorts"})
        )
        assert long_tag is not None
        self.assertEqual(long_tag["kind"], "video")
        live = map_youtube_video(
            youtube_video(
                "H56MKzA5eJo",
                duration="PT2H5M25S",
                live={"actualEndTime": "2026-10-22T22:00:00Z"},
                snippet={"title": "Megabonk", "liveBroadcastContent": "none"},
            )
        )
        assert live is not None
        self.assertEqual(live["kind"], "live")
        self.assertIsNone(map_youtube_video(youtube_video(snippet={"liveBroadcastContent": "upcoming"})))
        self.assertIsNone(map_youtube_video(youtube_video(snippet={"liveBroadcastContent": "live"})))
        self.assertIsNone(map_youtube_video(youtube_video(privacy="unlisted")))
        self.assertEqual(youtube_kind(30, replay=True, title="x", description=""), "live")


class ValidateTests(unittest.TestCase):
    def test_repository_files(self) -> None:
        self.assertEqual(validate_repository(ROOT), [])
        js = (ROOT / "site.js").read_text(encoding="utf-8")
        self.assertIn("const shown = unique.slice(0, 1);", js)
        self.assertIn('fetch("./twitch.json"', js)
        self.assertIn('fetch("./videos.json"', js)
        html = (ROOT / "arena" / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index('id="rumble"'), html.index('id="twitch"'))
        self.assertLess(html.index('id="twitch"'), html.index('id="youtube"'))
        self.assertIn("../data/arena-vods.json", html)
        self.assertIn("../data/arena/twitch.json", html)
        self.assertIn("../data/arena/youtube.json", html)
        self.assertIn('<h2 id="rumble"', html)
        self.assertIn('<h2 id="twitch"', html)
        self.assertIn('<h2 id="youtube"', html)
        self.assertIn("The latest recordings are listed below. Older recordings are on each platform's channel.", html)
        self.assertNotIn("The video catalog needs JavaScript.", html)
        self.assertNotIn('id="live-status"', html)
        self.assertNotIn('id="arena-live-title"', html)
        self.assertNotIn("Live status unavailable", html)
        self.assertIn('id="schedule-special"', html)
        self.assertIn("View full channel", html)
        self.assertIn("slot.hidden = !active;", js)
        self.assertEqual(check_static_cards(ROOT), [])
        from scripts.arena_catalog.render_static import check_homepage_static

        self.assertEqual(check_homepage_static(ROOT), [])
        home = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="home-schedule-status">See the weekly schedule</p>', home)
        self.assertIn("setupHomepageSchedule()", js)
        self.assertIn('status.textContent = "Next stream: " + next', js)
        self.assertIn("Treasure Hunt Wednesday: Map Fragment #3 at Friendship Villa | Fortnite", home)
        self.assertIn("Latest Rumble VOD", home)
        self.assertIn("Latest YouTube Short", home)
        self.assertNotIn("[Day, Date]", home)
        self.assertNotIn("[Time]", home)
        workflow = (ROOT / ".github" / "workflows" / "update-arena-catalog.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch", workflow)
        self.assertIn("0 12 * * *", workflow)
        self.assertIn("secrets.TWITCH_CLIENT_ID", workflow)
        self.assertIn("secrets.TWITCH_CLIENT_SECRET", workflow)
        self.assertIn("secrets.YOUTUBE_API_KEY", workflow)
        self.assertIn("contents: write", workflow)
        self.assertIn("pull-requests: write", workflow)
        self.assertIn("github.token", workflow)
        self.assertIn("scripts.arena_catalog.render_static", workflow)
        self.assertNotIn("git push origin main", workflow)
        self.assertNotIn("HEAD:main", workflow)
        self.assertNotIn("echo \"$TWITCH", workflow)
        self.assertNotIn("echo \"$YOUTUBE", workflow)
        publish_src = (ROOT / "scripts" / "arena_catalog" / "publish.py").read_text(encoding="utf-8")
        self.assertNotIn("--force", publish_src)
        self.assertNotIn("force-with-lease", publish_src)
        self.assertNotIn("HEAD:main", publish_src)

    def test_rejects_bad_records(self) -> None:
        document = twitch_document(
            [
                {
                    "id": "2",
                    "title": "Newer",
                    "publishedAt": "2026-11-01T00:00:00Z",
                    "watchUrl": "https://www.twitch.tv/videos/2",
                    "thumbnailUrl": None,
                    "durationSeconds": None,
                    "kind": "archive",
                },
                {
                    "id": "1",
                    "title": "Older",
                    "publishedAt": "2026-10-01T00:00:00Z",
                    "watchUrl": "https://www.twitch.tv/videos/1",
                    "thumbnailUrl": None,
                    "durationSeconds": 10,
                    "kind": "highlight",
                },
            ],
            NOW,
        )
        self.assertEqual(validate_document(document, "twitch", "twitch.json"), [])
        swapped = json.loads(json.dumps(document))
        swapped["items"].reverse()
        problems = validate_document(swapped, "twitch", "twitch.json")
        self.assertTrue(any("newest first" in problem for problem in problems))
        bad_kind = json.loads(json.dumps(document))
        bad_kind["items"][0]["kind"] = "short"
        self.assertTrue(validate_document(bad_kind, "twitch", "twitch.json"))
        secret_thumb = json.loads(json.dumps(document))
        secret_thumb["items"][0]["thumbnailUrl"] = "https://cdn.example/a.jpg?key=abcdefghi"
        self.assertTrue(any("credentials" in problem for problem in validate_document(secret_thumb, "twitch", "twitch.json")))
        duplicate = json.loads(json.dumps(document))
        duplicate["items"].append(dict(duplicate["items"][0]))
        duplicate["items"][-1]["publishedAt"] = "2026-09-01T00:00:00Z"
        self.assertTrue(any("duplicate" in problem for problem in validate_document(duplicate, "twitch", "twitch.json")))
        scripted = json.loads(json.dumps(document))
        scripted["items"][0]["title"] = "Hello </script>"
        self.assertTrue(validate_document(scripted, "twitch", "twitch.json"))


class UpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="arena-catalog-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        arena = self.root / "data" / "arena"
        arena.mkdir(parents=True)
        self.twitch_path = arena / "twitch.json"
        self.youtube_path = arena / "youtube.json"
        self.twitch_path.write_text(json.dumps(twitch_document([], NOW), indent=2) + "\n", encoding="utf-8")
        self.youtube_path.write_text(json.dumps(youtube_document([], NOW), indent=2) + "\n", encoding="utf-8")

    def test_missing_secrets_leave_files_and_hide_values(self) -> None:
        before = self.twitch_path.read_bytes()
        planted = "super-secret-value"
        result = update_catalogs(
            self.root,
            now=NOW,
            http=FakeHttp(lambda *args: (_ for _ in ()).throw(AssertionError("http called"))),
            env={"TWITCH_CLIENT_ID": "", "YOUTUBE_API_KEY": "", "UNRELATED": planted},
        )
        self.assertEqual(self.twitch_path.read_bytes(), before)
        self.assertEqual(result["changed"], [])
        blob = json.dumps(result)
        self.assertNotIn(planted, blob)
        self.assertIn("missing TWITCH_CLIENT_ID", blob)
        self.assertIn("missing YOUTUBE_API_KEY", blob)

    def test_failure_and_secret_are_not_written(self) -> None:
        before = self.youtube_path.read_bytes()

        def handler(url, method, headers, body):
            raise FetchError(f"playlist failed key={SECRET}")

        result = update_catalogs(
            self.root,
            now=NOW,
            http=FakeHttp(handler),
            env={
                "TWITCH_CLIENT_ID": "",
                "TWITCH_CLIENT_SECRET": "",
                "YOUTUBE_API_KEY": SECRET,
            },
        )
        self.assertEqual(self.youtube_path.read_bytes(), before)
        blob = json.dumps(result)
        self.assertNotIn(SECRET, blob)
        self.assertNotIn("key=", blob)
        self.assertIn("playlist request failed", blob)
        self.assertEqual(result["platforms"]["youtube"]["status"], "skipped")

    def test_twitch_pagination_and_empty_replacement(self) -> None:
        pages = {"n": 0}

        def handler(url, method, headers, body):
            if url.startswith("https://id.twitch.tv/oauth2/token"):
                self.assertIn(TWITCH_SECRET.encode(), body)
                return {"access_token": "token-value-not-logged"}
            if "helix/users" in url:
                return {"data": [{"id": "42", "login": "ferrouslion"}]}
            pages["n"] += 1
            if "after=" not in url:
                return {
                    "data": [twitch_video("11", published_at="2026-11-02T00:00:00Z", type="highlight", duration="10s")],
                    "pagination": {"cursor": "cursor-1"},
                }
            self.assertIn("after=cursor-1", url)
            return {"data": [twitch_video("10", published_at="2026-11-01T00:00:00Z", duration="")], "pagination": {}}

        result = update_catalogs(
            self.root,
            now=NOW,
            http=FakeHttp(handler),
            env={"TWITCH_CLIENT_ID": TWITCH_ID, "TWITCH_CLIENT_SECRET": TWITCH_SECRET, "YOUTUBE_API_KEY": ""},
        )
        self.assertEqual(result["platforms"]["twitch"]["status"], "updated")
        document = json.loads(self.twitch_path.read_text(encoding="utf-8"))
        self.assertEqual([item["id"] for item in document["items"]], ["11", "10"])
        self.assertEqual(document["items"][1]["durationSeconds"], None)
        self.assertNotIn(TWITCH_SECRET, self.twitch_path.read_text(encoding="utf-8"))
        again = self.twitch_path.read_bytes()
        second = update_catalogs(
            self.root,
            now=datetime(2026, 12, 17, tzinfo=timezone.utc),
            http=FakeHttp(handler),
            env={"TWITCH_CLIENT_ID": TWITCH_ID, "TWITCH_CLIENT_SECRET": TWITCH_SECRET, "YOUTUBE_API_KEY": ""},
        )
        self.assertEqual(second["platforms"]["twitch"]["status"], "unchanged")
        self.assertEqual(self.twitch_path.read_bytes(), again)

        def empty(url, method, headers, body):
            if "oauth2/token" in url:
                return {"access_token": "token-value-not-logged"}
            if "helix/users" in url:
                return {"data": [{"id": "42"}]}
            return {"data": [], "pagination": {}}

        emptied = update_catalogs(
            self.root,
            now=NOW,
            http=FakeHttp(empty),
            env={"TWITCH_CLIENT_ID": TWITCH_ID, "TWITCH_CLIENT_SECRET": TWITCH_SECRET, "YOUTUBE_API_KEY": ""},
        )
        self.assertEqual(emptied["platforms"]["twitch"]["status"], "updated")
        self.assertEqual(json.loads(self.twitch_path.read_text(encoding="utf-8"))["items"], [])

    def test_second_page_failure_keeps_file(self) -> None:
        before = self.twitch_path.read_bytes()

        def handler(url, method, headers, body):
            if "oauth2/token" in url:
                return {"access_token": "token-value-not-logged"}
            if "helix/users" in url:
                return {"data": [{"id": "42"}]}
            if "after=" not in url:
                return {"data": [twitch_video()], "pagination": {"cursor": "next"}}
            raise FetchError("HTTP 500")

        result = update_catalogs(
            self.root,
            now=NOW,
            http=FakeHttp(handler),
            env={"TWITCH_CLIENT_ID": TWITCH_ID, "TWITCH_CLIENT_SECRET": TWITCH_SECRET, "YOUTUBE_API_KEY": ""},
        )
        self.assertEqual(result["platforms"]["twitch"]["status"], "skipped")
        self.assertEqual(self.twitch_path.read_bytes(), before)

    def test_youtube_drops_upcoming_and_marks_kinds(self) -> None:
        def handler(url, method, headers, body):
            self.assertNotIn("print", url)
            if "playlistItems" in url:
                return {
                    "items": [
                        {"snippet": {"title": "soon", "publishedAt": "2026-12-01T00:00:00Z", "resourceId": {"videoId": "IORxaSIF3mA"}}, "contentDetails": {"videoId": "IORxaSIF3mA"}},
                        {"snippet": {"title": "A short clip", "publishedAt": "2026-10-31T19:21:52Z", "resourceId": {"videoId": "C5P8h7Rx11I"}}, "contentDetails": {"videoId": "C5P8h7Rx11I"}},
                        {"snippet": {"title": "Horizon", "publishedAt": "2026-05-18T22:53:51Z", "resourceId": {"videoId": "tDQD_xqezgQ"}}, "contentDetails": {"videoId": "tDQD_xqezgQ"}},
                    ]
                }
            if "videos?" in url or "/videos?" in url:
                return {
                    "items": [
                        youtube_video("IORxaSIF3mA", snippet={"title": "soon", "liveBroadcastContent": "upcoming", "publishedAt": "2026-12-01T00:00:00Z"}),
                        youtube_video("C5P8h7Rx11I"),
                        youtube_video("tDQD_xqezgQ", duration="PT2M1S", snippet={"title": "Horizon Forbidden West is beautiful!", "publishedAt": "2026-05-18T22:53:51Z"}),
                    ]
                }
            raise FetchError("unexpected url")

        result = update_catalogs(
            self.root,
            now=NOW,
            http=FakeHttp(handler),
            env={"TWITCH_CLIENT_ID": "", "TWITCH_CLIENT_SECRET": "", "YOUTUBE_API_KEY": SECRET},
        )
        self.assertEqual(result["platforms"]["youtube"]["status"], "updated")
        document = json.loads(self.youtube_path.read_text(encoding="utf-8"))
        self.assertEqual([item["id"] for item in document["items"]], ["C5P8h7Rx11I", "tDQD_xqezgQ"])
        self.assertEqual(document["items"][0]["kind"], "short")
        self.assertEqual(document["items"][1]["kind"], "video")
        self.assertNotIn(SECRET, self.youtube_path.read_text(encoding="utf-8"))
        self.assertNotIn("IORxaSIF3mA", self.youtube_path.read_text(encoding="utf-8"))


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=repo, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    return result.stdout.strip()


class PublishTests(unittest.TestCase):
    def setUp(self) -> None:
        base = Path(tempfile.mkdtemp(prefix="arena-publish-"))
        self.addCleanup(lambda: shutil.rmtree(base, ignore_errors=True))
        self.remote = base / "remote.git"
        self.work = base / "work"
        self.result = base / "result"
        subprocess.run(["git", "init", "--bare", "-b", "main", str(self.remote)], check=True, capture_output=True)
        subprocess.run(["git", "init", "-b", "main", str(self.work)], check=True, capture_output=True)
        _git(self.work, "config", "user.name", "Test")
        _git(self.work, "config", "user.email", "test@example.com")
        arena = self.work / "data" / "arena"
        arena.mkdir(parents=True)
        (arena / "twitch.json").write_text(json.dumps(twitch_document([], NOW), indent=2) + "\n", encoding="utf-8")
        (arena / "youtube.json").write_text(json.dumps(youtube_document([], NOW), indent=2) + "\n", encoding="utf-8")
        (self.work / "README.md").write_text("hi\n", encoding="utf-8")
        _git(self.work, "remote", "add", "origin", str(self.remote))
        _git(self.work, "add", ".")
        _git(self.work, "commit", "-m", "init")
        _git(self.work, "push", "-u", "origin", "main")
        self.main_sha = _git(self.remote, "rev-parse", "main")
        self.bin_dir = base / "bin"
        self.bin_dir.mkdir()
        self.gh_log = base / "gh.log"
        self.git_log = base / "git.log"
        self.prs = base / "prs.json"
        self.prs.write_text("[]\n", encoding="utf-8")
        real_git = shutil.which("git")
        if not real_git:
            raise AssertionError("git is required")
        (self.bin_dir / "git").write_text(
            "\n".join(
                [
                    "#!/usr/bin/env python3",
                    "import json, os, sys",
                    "from pathlib import Path",
                    "args = sys.argv[1:]",
                    "log = Path(os.environ['FAKE_GIT_LOG'])",
                    "previous = log.read_text() if log.exists() else ''",
                    "log.write_text(previous + json.dumps(args) + '\\n')",
                    "if args and args[0] == 'push':",
                    "    joined = ' '.join(args)",
                    "    if any(flag == '-f' or flag.startswith('--force') for flag in args):",
                    "        print('refusing force push', file=sys.stderr)",
                    "        raise SystemExit(1)",
                    "    if any(token in ('main', 'HEAD:main', 'refs/heads/main', 'HEAD:refs/heads/main') for token in args):",
                    "        print('refusing to push main', file=sys.stderr)",
                    "        raise SystemExit(1)",
                    f"os.execv({real_git!r}, [{real_git!r}, *args])",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        (self.bin_dir / "git").chmod(0o755)
        (self.bin_dir / "gh").write_text(
            "\n".join(
                [
                    "#!/usr/bin/env python3",
                    "import json, os, sys",
                    "from pathlib import Path",
                    "log = Path(os.environ['FAKE_GH_LOG'])",
                    "args = sys.argv[1:]",
                    "previous = log.read_text() if log.exists() else ''",
                    "log.write_text(previous + json.dumps(args) + '\\n')",
                    "if os.environ.get('FAKE_GH_FAIL') == '1':",
                    "    print('nope key=super-secret-value ghp_abcdefghijklmnopqrstuvwxyz', file=sys.stderr)",
                    "    raise SystemExit(1)",
                    "if args[:2] == ['pr', 'list']:",
                    "    print(Path(os.environ['FAKE_GH_PRS']).read_text())",
                    "    raise SystemExit(0)",
                    "if args[:2] == ['pr', 'create']:",
                    "    print('https://github.com/ferrouslion/ferrouslion.github.io/pull/41')",
                    "    raise SystemExit(0)",
                    "if args[:2] == ['pr', 'edit']:",
                    "    raise SystemExit(0)",
                    "print('unexpected', args, file=sys.stderr)",
                    "raise SystemExit(1)",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        (self.bin_dir / "gh").chmod(0o755)
        self.env = os.environ.copy()
        self.env["PATH"] = str(self.bin_dir) + os.pathsep + self.env.get("PATH", "")
        self.env["FAKE_GH_LOG"] = str(self.gh_log)
        self.env["FAKE_GH_PRS"] = str(self.prs)
        self.env["FAKE_GIT_LOG"] = str(self.git_log)
        self.env["GH_TOKEN"] = "ghp_thismustnotappearanywhere"
        self.env["GITHUB_RUN_ID"] = "999001"
        self.env.pop("TWITCH_CLIENT_SECRET", None)
        self.env["GIT_TERMINAL_PROMPT"] = "0"

    def _write_change(self, video_id: str) -> None:
        document = twitch_document(
            [
                {
                    "id": video_id,
                    "title": "Catalog row",
                    "publishedAt": "2026-11-18T22:54:52Z",
                    "watchUrl": f"https://www.twitch.tv/videos/{video_id}",
                    "thumbnailUrl": None,
                    "durationSeconds": 12,
                    "kind": "archive",
                }
            ],
            NOW,
        )
        path = self.work / "data" / "arena" / "twitch.json"
        path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        self.result.mkdir(exist_ok=True)
        (self.result / "changed.txt").write_text("data/arena/twitch.json\n", encoding="utf-8")
        (self.result / "pr-title.txt").write_text("Refresh Arena video catalog\n", encoding="utf-8")
        (self.result / "pr-body.md").write_text("Body without secrets.\n", encoding="utf-8")
        (self.result / "commit-message.txt").write_text("Refresh Arena video catalog\n", encoding="utf-8")

    def _refresh_heads(self) -> list[str]:
        listing = _git(self.remote, "for-each-ref", "--format=%(refname:short)", "refs/heads/arena-catalog/")
        return [line for line in listing.splitlines() if line]

    def _assert_safe_pushes(self) -> None:
        if not self.git_log.exists():
            return
        for line in self.git_log.read_text(encoding="utf-8").splitlines():
            if not line:
                continue
            args = json.loads(line)
            if not args or args[0] != "push":
                continue
            self.assertFalse(any(flag == "-f" or str(flag).startswith("--force") for flag in args))
            self.assertNotIn("main", args)
            self.assertNotIn("HEAD:main", args)
            self.assertNotIn("refs/heads/main", args)
            self.assertNotIn("HEAD:refs/heads/main", args)

    def test_refresh_branch_helpers(self) -> None:
        self.assertTrue(is_refresh_branch("arena-catalog/refresh"))
        self.assertTrue(is_refresh_branch("arena-catalog/refresh-20261224T000512Z-999001"))
        self.assertFalse(is_refresh_branch("main"))
        self.assertFalse(is_refresh_branch("arena-catalog/other"))
        name = fresh_branch_name(now=NOW, run_id="999001")
        self.assertEqual(name, "arena-catalog/refresh-20261216T203500Z-999001")
        self.assertTrue(is_refresh_branch(name))

    def test_creates_fresh_branch_when_leftover_refresh_exists(self) -> None:
        _git(self.work, "checkout", "-b", "arena-catalog/refresh")
        (self.work / "README.md").write_text("leftover refresh branch\n", encoding="utf-8")
        _git(self.work, "add", "README.md")
        _git(self.work, "commit", "-m", "leftover catalog branch")
        _git(self.work, "push", "origin", "arena-catalog/refresh")
        leftover = _git(self.remote, "rev-parse", "arena-catalog/refresh")
        _git(self.work, "checkout", "main")
        self._write_change("100")
        action = publish(self.work, self.result, repo="ferrouslion/ferrouslion.github.io", env=self.env)
        self.assertEqual(action, "created")
        self.assertEqual(_git(self.remote, "rev-parse", "main"), self.main_sha)
        self.assertEqual(_git(self.remote, "rev-parse", "arena-catalog/refresh"), leftover)
        heads = [name for name in self._refresh_heads() if name != "arena-catalog/refresh"]
        self.assertEqual(len(heads), 1)
        branch = heads[0]
        self.assertTrue(branch.startswith("arena-catalog/refresh-"))
        self.assertTrue(is_refresh_branch(branch))
        branch_sha = _git(self.remote, "rev-parse", branch)
        self.assertNotEqual(branch_sha, self.main_sha)
        shown = _git(self.work, "show", f"{branch_sha}:data/arena/twitch.json")
        self.assertIn('"id": "100"', shown)
        log = self.gh_log.read_text(encoding="utf-8")
        self.assertIn("pr", log)
        self.assertIn("create", log)
        self.assertIn(branch, log)
        self.assertNotIn("ghp_thismustnotappearanywhere", log)
        self._assert_safe_pushes()

    def test_creates_then_updates_without_pushing_main(self) -> None:
        self._write_change("100")
        action = publish(self.work, self.result, repo="ferrouslion/ferrouslion.github.io", env=self.env)
        self.assertEqual(action, "created")
        self.assertEqual(_git(self.remote, "rev-parse", "main"), self.main_sha)
        heads = self._refresh_heads()
        self.assertEqual(len(heads), 1)
        branch = heads[0]
        self.assertTrue(branch.startswith("arena-catalog/refresh-"))
        branch_sha = _git(self.remote, "rev-parse", branch)
        self.assertNotEqual(branch_sha, self.main_sha)
        shown = _git(self.work, "show", f"{branch_sha}:data/arena/twitch.json")
        self.assertIn('"id": "100"', shown)
        log = self.gh_log.read_text(encoding="utf-8")
        self.assertIn("pr", log)
        self.assertIn("create", log)
        self.assertNotIn("ghp_thismustnotappearanywhere", log)
        self.prs.write_text(
            json.dumps(
                [
                    {
                        "number": 41,
                        "headRefName": branch,
                        "url": "https://github.com/ferrouslion/ferrouslion.github.io/pull/41",
                    }
                ]
            ),
            encoding="utf-8",
        )
        _git(self.work, "checkout", "main")
        self._write_change("200")
        action = publish(self.work, self.result, repo="ferrouslion/ferrouslion.github.io", env=self.env)
        self.assertEqual(action, "updated")
        self.assertEqual(_git(self.remote, "rev-parse", "main"), self.main_sha)
        self.assertEqual(self._refresh_heads(), [branch])
        # merge-base --is-ancestor exits 0 and prints nothing. Confirm the old commit remains.
        self.assertEqual(_git(self.work, "merge-base", "--is-ancestor", branch_sha, f"origin/{branch}"), "")
        latest = _git(self.remote, "rev-parse", branch)
        shown = _git(self.work, "show", f"{latest}:data/arena/twitch.json")
        self.assertIn('"id": "200"', shown)
        commands = [json.loads(line) for line in self.gh_log.read_text(encoding="utf-8").splitlines() if line]
        self.assertTrue(any(cmd[:2] == ["pr", "edit"] and cmd[2] == "41" for cmd in commands))
        self._assert_safe_pushes()

    def test_updates_open_pr_after_merging_origin_main(self) -> None:
        self._write_change("100")
        self.assertEqual(
            publish(self.work, self.result, repo="ferrouslion/ferrouslion.github.io", env=self.env),
            "created",
        )
        branch = self._refresh_heads()[0]
        first_sha = _git(self.remote, "rev-parse", branch)
        _git(self.work, "checkout", "main")
        (self.work / "README.md").write_text("main moved\n", encoding="utf-8")
        _git(self.work, "add", "README.md")
        _git(self.work, "commit", "-m", "advance main")
        _git(self.work, "push", "origin", "main")
        new_main = _git(self.remote, "rev-parse", "main")
        self.assertNotEqual(new_main, self.main_sha)
        self.prs.write_text(
            json.dumps(
                [
                    {
                        "number": 41,
                        "headRefName": branch,
                        "url": "https://github.com/ferrouslion/ferrouslion.github.io/pull/41",
                    }
                ]
            ),
            encoding="utf-8",
        )
        self._write_change("200")
        action = publish(self.work, self.result, repo="ferrouslion/ferrouslion.github.io", env=self.env)
        self.assertEqual(action, "updated")
        self.assertEqual(_git(self.remote, "rev-parse", "main"), new_main)
        latest = _git(self.remote, "rev-parse", branch)
        self.assertEqual(_git(self.work, "merge-base", "--is-ancestor", first_sha, latest), "")
        self.assertEqual(_git(self.work, "merge-base", "--is-ancestor", new_main, latest), "")
        shown = _git(self.work, "show", f"{latest}:data/arena/twitch.json")
        self.assertIn('"id": "200"', shown)
        readme = _git(self.work, "show", f"{latest}:README.md")
        self.assertEqual(readme, "main moved")
        self._assert_safe_pushes()

    def test_rejects_unexpected_path_and_redacts_gh_errors(self) -> None:
        self.result.mkdir()
        (self.result / "changed.txt").write_text("README.md\n", encoding="utf-8")
        with self.assertRaises(PublishError):
            publish(self.work, self.result, repo="ferrouslion/ferrouslion.github.io", env=self.env)
        self.assertEqual(_git(self.remote, "rev-parse", "main"), self.main_sha)
        self._write_change("100")
        self.env["FAKE_GH_FAIL"] = "1"
        with self.assertRaises(PublishError) as caught:
            publish(self.work, self.result, repo="ferrouslion/ferrouslion.github.io", env=self.env)
        message = str(caught.exception)
        self.assertNotIn("super-secret-value", message)
        self.assertNotIn("ghp_abcdefghijklmnopqrstuvwxyz", message)
        self.assertNotIn("ghp_thismustnotappearanywhere", message)
        self.assertEqual(_git(self.remote, "rev-parse", "main"), self.main_sha)
        self._assert_safe_pushes()

    def test_refuses_main_and_force_push_targets(self) -> None:
        from scripts.arena_catalog.publish import _assert_branch_allowed, _push

        with self.assertRaises(PublishError):
            _assert_branch_allowed("main")
        with self.assertRaises(PublishError):
            _assert_branch_allowed("master")
        _git(self.work, "checkout", "main")
        with self.assertRaises(PublishError):
            _push(self.work, self.env, "arena-catalog/refresh-20261216T203500Z-999001")
        self.assertEqual(_git(self.remote, "rev-parse", "main"), self.main_sha)
        self._assert_safe_pushes()


class StaticCardTests(unittest.TestCase):
    def test_chicago_date_matches_page_label(self) -> None:
        self.assertEqual(format_catalog_date("2026-11-18T23:19:21+00:00"), "Nov 18, 2026, 5:19 PM CT")
        self.assertEqual(format_catalog_date("2026-10-31T19:21:52Z"), "Oct 31, 2026, 2:21 PM CT")

    def test_rendered_cards_match_newest_catalog_rows(self) -> None:
        html = (ROOT / "arena" / "index.html").read_text(encoding="utf-8")
        rendered = render_arena_html(ROOT, html)
        rumble = json.loads((ROOT / "data" / "arena-vods.json").read_text(encoding="utf-8"))
        twitch = json.loads((ROOT / "data" / "arena" / "twitch.json").read_text(encoding="utf-8"))
        youtube = json.loads((ROOT / "data" / "arena" / "youtube.json").read_text(encoding="utf-8"))
        self.assertIn(rumble["items"][0]["title"], rendered)
        self.assertIn(twitch["items"][0]["title"], rendered)
        self.assertIn(youtube["items"][0]["title"].replace('"', "&quot;"), rendered)
        self.assertIn("Watch on Rumble", rendered)
        self.assertIn("Watch on Twitch", rendered)
        self.assertIn("Watch on YouTube", rendered)
        self.assertIn("Past broadcast", rendered)
        self.assertIn("Short", rendered)
        self.assertLessEqual(rendered.count('id="arena-rumble"'), 1)
        rumble_list = rendered.split('id="arena-rumble"', 1)[1].split("</ul>", 1)[0]
        self.assertEqual(rumble_list.count("<li>"), min(STATIC_LIMIT, len(rumble["items"])))
        twitch_list = rendered.split('id="arena-twitch"', 1)[1].split("</ul>", 1)[0]
        self.assertEqual(twitch_list.count("<li>"), min(STATIC_LIMIT, len(twitch["items"])))
        youtube_list = rendered.split('id="arena-youtube"', 1)[1].split("</ul>", 1)[0]
        self.assertEqual(youtube_list.count("<li>"), min(STATIC_LIMIT, len(youtube["items"])))
        js = (ROOT / "site.js").read_text(encoding="utf-8")
        self.assertIn('moreBtn.textContent = "Show more " + spec.name + " videos"', js)
        self.assertNotIn('moreBtn.textContent = "Show more";', js)
        self.assertIn("if (failed)", js)
        self.assertIn("staticCards", js)

    def test_check_fails_when_rumble_json_drifts(self) -> None:
        scratch = Path(tempfile.mkdtemp(prefix="arena-static-"))
        self.addCleanup(lambda: shutil.rmtree(scratch, ignore_errors=True))
        shutil.copytree(ROOT / "arena", scratch / "arena")
        shutil.copytree(ROOT / "data", scratch / "data")
        self.assertEqual(check_static_cards(scratch), [])
        rumble_path = scratch / "data" / "arena-vods.json"
        document = json.loads(rumble_path.read_text(encoding="utf-8"))
        document["items"][0]["title"] = "Drifted Rumble title"
        rumble_path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        problems = check_static_cards(scratch)
        self.assertTrue(problems)
        self.assertTrue(any("out of date" in problem for problem in problems))
        self.assertTrue(write_arena_html(scratch))
        self.assertEqual(check_static_cards(scratch), [])
        html = (scratch / "arena" / "index.html").read_text(encoding="utf-8")
        self.assertIn("Drifted Rumble title", html)

    def test_schedule_state_follows_notice_dates(self) -> None:
        html = (ROOT / "arena" / "index.html").read_text(encoding="utf-8")
        during = apply_schedule_state(html, "2026-12-28")
        self.assertIn('id="arena-schedule-status">Regular schedule</p>', during)
        notice = during.split('id="schedule-special"', 1)[1].split(">", 1)[0]
        self.assertNotIn("hidden", notice)
        self.assertIn('data-date="2027-01-01"', notice)
        last_day = apply_schedule_state(html, "2027-01-01")
        last_notice = last_day.split('id="schedule-special"', 1)[1].split(">", 1)[0]
        self.assertNotIn("hidden", last_notice)
        after = apply_schedule_state(html, "2027-01-02")
        self.assertIn('id="arena-schedule-status">Regular schedule</p>', after)
        expired = after.split('id="schedule-special"', 1)[1].split(">", 1)[0]
        self.assertIn("hidden", expired)
        rendered_after = render_arena_html(ROOT, html, today="2027-01-02")
        self.assertIn('id="arena-schedule-status">Regular schedule</p>', rendered_after)
        break_html = (
            '<article class="card hairline schedule-special" id="schedule-special" data-date="2026-12-25">'
            "</article>"
            '<p class="arena-note" id="arena-schedule-status">Regular schedule</p>'
        )
        during_break = apply_schedule_state(break_html, "2026-12-22")
        self.assertIn('id="arena-schedule-status">On break</p>', during_break)

    def test_homepage_schedule_status_follows_chicago_date(self) -> None:
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from scripts.arena_catalog.render_static import homepage_schedule_status, next_homepage_stream

        chicago = ZoneInfo("America/Chicago")
        during = homepage_schedule_status(datetime(2026, 12, 22, 12, 0, tzinfo=chicago))
        self.assertEqual(
            during,
            "No streams this week &mdash; Christmas break. Streams resume Monday, Dec 28.",
        )
        after = homepage_schedule_status(datetime(2026, 12, 26, 12, 0, tzinfo=chicago))
        self.assertEqual(after, "Next stream: Monday, Dec 28 · 1:30 PM CT")
        self.assertEqual(
            next_homepage_stream(datetime(2026, 12, 28, 20, 0, tzinfo=chicago)),
            "Monday, Dec 28 · 1:30 PM CT",
        )
        self.assertEqual(
            next_homepage_stream(datetime(2026, 12, 30, 12, 0, tzinfo=chicago)),
            "Wednesday, Dec 30 · 1:30 PM CT",
        )
        self.assertEqual(
            next_homepage_stream(datetime(2027, 1, 2, 12, 0, tzinfo=chicago)),
            "Monday, Jan 4 · 5:30 PM CT",
        )
        self.assertNotIn("[Day, Date]", after)
        self.assertNotIn("[Time]", after)

    def _homepage_scratch(self) -> Path:
        scratch = Path(tempfile.mkdtemp(prefix="arena-home-"))
        self.addCleanup(lambda: shutil.rmtree(scratch, ignore_errors=True))
        shutil.copytree(ROOT / "data", scratch / "data")
        shutil.copy2(ROOT / "index.html", scratch / "index.html")
        return scratch

    def test_homepage_check_stays_green_across_chicago_dates(self) -> None:
        from zoneinfo import ZoneInfo

        from scripts.arena_catalog.render_static import (
            check_homepage_static,
            homepage_static_schedule_status,
            render_homepage_html,
        )

        chicago = ZoneInfo("America/Chicago")
        scratch = self._homepage_scratch()
        self.assertEqual(homepage_static_schedule_status(), "See the weekly schedule")
        dates = (
            datetime(2026, 12, 22, 12, 0, tzinfo=chicago),  # Christmas break
            datetime(2026, 12, 26, 12, 0, tzinfo=chicago),  # after break, before override
            datetime(2026, 12, 28, 20, 0, tzinfo=chicago),  # first override day
            datetime(2026, 12, 30, 12, 0, tzinfo=chicago),  # during override, Wednesday
            datetime(2027, 1, 1, 18, 0, tzinfo=chicago),  # last override day
            datetime(2027, 1, 2, 12, 0, tzinfo=chicago),  # after override week
            datetime(2027, 1, 4, 12, 0, tzinfo=chicago),  # standing Monday cadence
        )
        html = (scratch / "index.html").read_text(encoding="utf-8")
        for moment in dates:
            with self.subTest(day=moment.date().isoformat()):
                rendered = render_homepage_html(scratch, html, now=moment, apply_notices=False)
                self.assertIn(
                    'id="home-schedule-status">See the weekly schedule</p>',
                    rendered,
                )
                self.assertNotIn("Next stream:", rendered.split('id="home-schedule-status"', 1)[1].split("</p>", 1)[0])
                (scratch / "index.html").write_text(rendered, encoding="utf-8")
                self.assertEqual(check_homepage_static(scratch, now=moment), [])
                html = rendered

        live = (ROOT / "index.html").read_text(encoding="utf-8")
        for moment in dates:
            with self.subTest(repo_day=moment.date().isoformat()):
                self.assertEqual(check_homepage_static(ROOT, now=moment), [])
        self.assertIn('id="home-schedule-status">See the weekly schedule</p>', live)

    def test_homepage_check_rejects_stale_or_inconsistent_status(self) -> None:
        from zoneinfo import ZoneInfo

        from scripts.arena_catalog.render_static import check_homepage_static, write_homepage_html

        chicago = ZoneInfo("America/Chicago")
        scratch = self._homepage_scratch()
        write_homepage_html(scratch, now=datetime(2026, 12, 30, 12, 0, tzinfo=chicago))
        self.assertEqual(check_homepage_static(scratch), [])
        path = scratch / "index.html"
        current = path.read_text(encoding="utf-8")
        stale = current.replace(
            'id="home-schedule-status">See the weekly schedule</p>',
            'id="home-schedule-status">Next stream: Monday, Dec 28 · 1:30 PM CT</p>',
            1,
        )
        path.write_text(stale, encoding="utf-8")
        stale_problems = check_homepage_static(
            scratch, now=datetime(2026, 12, 30, 12, 0, tzinfo=chicago)
        )
        self.assertTrue(stale_problems)
        self.assertTrue(any("out of date" in problem for problem in stale_problems))

        today_line = current.replace(
            'id="home-schedule-status">See the weekly schedule</p>',
            'id="home-schedule-status">Next stream: Wednesday, Dec 30 · 1:30 PM CT</p>',
            1,
        )
        path.write_text(today_line, encoding="utf-8")
        today_problems = check_homepage_static(
            scratch, now=datetime(2026, 12, 30, 12, 0, tzinfo=chicago)
        )
        self.assertTrue(today_problems)

        wrong = current.replace(
            'id="home-schedule-status">See the weekly schedule</p>',
            'id="home-schedule-status">Next stream: Friday, Dec 25 · 9:00 AM CT</p>',
            1,
        )
        path.write_text(wrong, encoding="utf-8")
        wrong_problems = check_homepage_static(
            scratch, now=datetime(2027, 1, 2, 12, 0, tzinfo=chicago)
        )
        self.assertTrue(wrong_problems)

        path.write_text(current, encoding="utf-8")
        write_homepage_html(scratch, now=datetime(2027, 1, 4, 12, 0, tzinfo=chicago))
        restored = path.read_text(encoding="utf-8")
        self.assertIn('id="home-schedule-status">See the weekly schedule</p>', restored)
        self.assertEqual(
            check_homepage_static(scratch, now=datetime(2027, 1, 4, 12, 0, tzinfo=chicago)),
            [],
        )


class RedactTests(unittest.TestCase):
    def test_patterns(self) -> None:
        raw = "key=abcdefghi Bearer hunter2 ghp_abcdefghijklmnopqrstuvwxyz x-access-token:secret@"
        cleaned = redact(raw, ["hunter2-extra"])
        self.assertNotIn("abcdefghi", cleaned)
        self.assertNotIn("ghp_", cleaned)
        self.assertNotIn("x-access-token:secret", cleaned)
        self.assertIn("(redacted)", cleaned)


if __name__ == "__main__":
    unittest.main()
