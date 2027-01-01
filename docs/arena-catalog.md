# The Roar video catalog

`/arena/` lists recordings in three sections, in this order: Rumble, Twitch, YouTube. Each section is newest first. TikTok and X are not sections. They can be added later. They are not built, and nothing here calls them.

The homepage Rumble list is separate. It still reads the inline block in `index.html`, keeps at most three videos, and displays the newest one. The static Latest Rumble VOD card is rendered from that block. The static Latest YouTube Short card is rendered from the newest `kind: short` row in `data/arena/youtube.json`. JavaScript may then refresh the Short from root `videos.json`. If that enhancement fails, the static cards stay. Root `twitch.json` is unchanged; the homepage no longer shows a Twitch row.

## Rumble

Source: `data/arena-vods.json`.

Rumble has no official public video-listing API. The owner's Rumble Live Stream API returns follower, subscription, and gift totals, plus current livestreams. It does not return past videos. oEmbed (`https://rumble.com/api/Media/oembed.json?url=<watch url>`) works for one known watch URL. It is not a catalog.

The Rumble section reads `data/arena-vods.json` as it already exists. Do not rename it, delete it, or replace it with another file. Add a video by hand, or run **Add New Rumble VOD**. See [rumble-vods.md](rumble-vods.md). The Arena refresh workflow does not fetch Rumble.

## Twitch

Source: `data/arena/twitch.json`.

API: Helix Get Videos for login `ferrouslion`, `type=all` (archive, highlight, and upload), 100 per page, following the pagination cursor. The list is whatever Helix returns on the last successful run. Past broadcasts expire, so a video that leaves Helix is dropped the next time the fetch succeeds. A successful empty list replaces the file. A failed call leaves the file as it is.

Secrets: `TWITCH_CLIENT_ID` and `TWITCH_CLIENT_SECRET`. Both are already repository secrets (the update-videos workflow uses them). The workflow uses the client-credentials grant. It does not store the access token.

The file was seeded from the three archives in root `twitch.json`. Durations are null until a successful Helix run fills them in. Root `twitch.json` stays the legacy feed of three archives. Do not point the homepage at the Arena file.

Helix `thumbnail_url` values contain `%{width}` and `%{height}`. The workflow replaces those with `640` and `360`. An empty thumbnail (the video is still processing) is stored as null, and the page shows the crest.

## YouTube

Source: `data/arena/youtube.json`.

API: YouTube Data API v3. `playlistItems` reads the uploads playlist `UUpGXjtF4LLnHf9ES3fNwSQQ` (channel `UCpGXjtF4LLnHf9ES3fNwSQQ`). `videos.list` supplies duration, privacy, and live status.

Secret: `YOUTUBE_API_KEY`. This repository secret is not set yet. The owner adds it. Until then the workflow logs a notice and leaves the file unchanged.

The seed file is the public catalog fetched on 2026-12-16: 22 videos (16 shorts, 3 live replays, 3 regular videos). One stale upcoming placeholder (`IORxaSIF3mA`) is not included.

A video is omitted when `liveBroadcastContent` is `live` or `upcoming`, or when it is not public. Kinds:

- `live`: a completed livestream (`liveStreamingDetails` has an actual start or end, and the video is not live now or upcoming).
- `short`: not a livestream, and either the duration is 60 seconds or less, or the duration is 180 seconds or less and the title or description contains `#shorts`.
- `video`: every other public upload.

Thumbnails are `https://i.ytimg.com/vi/<id>/hqdefault.jpg`. Shorts link to `https://www.youtube.com/shorts/<id>`. Other videos link to `https://www.youtube.com/watch?v=<id>`.

## Refresh

Workflow: `.github/workflows/update-arena-catalog.yml`.

It runs on `workflow_dispatch`, and every day at 12:00 UTC. That is 6:00 AM US Central during standard time and 7:00 AM US Central during daylight time.

The job checks out `main`, fetches Twitch and YouTube, rewrites the static Arena cards from the catalog JSON, rewrites the homepage Latest content cards and schedule status, and if a file changed opens or updates one pull request. When no Arena catalog refresh pull request is open, it creates a fresh branch under `arena-catalog/refresh-...` and pushes that branch with a regular push. When an open Arena catalog refresh pull request already exists, it updates that pull request's branch with a fast-forward push, merging `origin/main` when needed. Pushes are never forced. It does not merge. It does not push to `main`. Each platform is independent. Missing secrets or a failed request skip that platform, leave its file unchanged, and the job still exits 0. The static cards cover Rumble as well, so a Rumble edit that lands on `main` is picked up the next time this workflow rewrites `arena/index.html`. The same render also refreshes the homepage Rumble card from `#featured-rumble-data`, the homepage YouTube Short from `data/arena/youtube.json`, and the homepage schedule status. The static status line is the durable fallback `See the weekly schedule`. `setupHomepageSchedule()` in `site.js` replaces that line with the current America/Chicago next stream, including holidays off and any active date-gated override.

The workflow does not print secret values. The YouTube key is a query parameter, so errors from that call are not logged with the request URL.

Permissions on that workflow: `contents: write` and `pull-requests: write`.

Opening the pull request uses the same repository setting as Add New Rumble VOD: Actions must be allowed to create pull requests. This workflow does not change repository settings. Pull requests opened by the workflow's `GITHUB_TOKEN` may not start other workflows. The publish step validates the catalog files before it commits.

`update-videos.yml` is a different workflow. It still updates root `videos.json` and root `twitch.json`, and it can push those files to `main`. The Arena workflow does not edit it.

## Checks

`.github/workflows/arena-catalog-checks.yml` runs `scripts/arena_catalog/run_checks.sh` when a pull request or push touches the catalog data, the Arena page, `site.js`, these scripts, or the workflow files. The script is standard-library unit tests plus a validator for:

- `data/arena-vods.json`
- `data/arena/twitch.json`
- `data/arena/youtube.json`

It also fails when the static cards in `arena/index.html` or the homepage cards in `index.html` drift from those files, or when the homepage schedule status is not the durable fallback `See the weekly schedule`. The check does not require that fallback to equal today's computed next stream, so a Chicago date rollover does not fail the job. A manual Rumble edit to `data/arena-vods.json` or `#featured-rumble-data` must be followed by `python3 -m scripts.arena_catalog.render_static --root .`.

URLs are parsed and compared. They are not fetched.

## Page

Jump links near the top go to `#rumble`, `#twitch`, and `#youtube`. Section headings are `h2`. Video titles are `h3`. Dates render in America/Chicago with a CT label. Each list is pre-rendered with the 3–5 newest cards so the catalog is readable without JavaScript. JavaScript then replaces those cards with the full list and shows 12 videos, then a Show more button that keeps the platform name. If that enhancement fails, the static cards stay. The static schedule notice and `On break` / `Regular schedule` label are written from the notice dates, so a visitor without JavaScript still sees an active break. A `data-kind="override"` notice stays visible on its dates without switching the label to `On break`. JavaScript hides an expired notice and returns the label to `Regular schedule`. Images are lazy-loaded and sit in a 16:9 frame. An empty section, or a section whose file fails to load and has no static cards, links to that channel:

- Rumble: `https://rumble.com/user/ferrouslion`
- Twitch: `https://www.twitch.tv/ferrouslion`
- YouTube: `https://www.youtube.com/@ferrouslion`

## Item fields

Twitch and YouTube items use `id`, `title`, `publishedAt` (ISO UTC), `watchUrl`, `thumbnailUrl` (or null), `durationSeconds` (or null), and `kind`.

Rumble items stay in the shape `data/arena-vods.json` already uses. They do not need `kind`.

`kind` for Twitch is `archive`, `highlight`, or `upload`. On the page those read Past broadcast, Highlight, and Upload. YouTube `kind` is `video`, `live`, or `short`. The page badges live replays and shorts. A regular YouTube video has no badge.

## Secrets

| Name | Status |
| --- | --- |
| `TWITCH_CLIENT_ID` | Already a repository secret |
| `TWITCH_CLIENT_SECRET` | Already a repository secret |
| `YOUTUBE_API_KEY` | The owner adds this before YouTube can refresh |

Names only. Do not commit values.
