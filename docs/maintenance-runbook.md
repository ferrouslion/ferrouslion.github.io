# ferrouslion.com maintenance runbook

Practical steps for routine changes to the public site in this repository. The site is static HTML, CSS, and JavaScript served by GitHub Pages. There is no build step.

## Rules for every change

- Never push directly to `main`. Work on a branch and open a pull request.
- A pull request is merged only after FerrousLion approves that specific pull request by number and exact head SHA, in his own words. If the head SHA changes after approval, ask again.
- Merging to `main` publishes the site through GitHub Pages. Do not merge or deploy without that approval.
- Keep HTML entities (`&amp;`, `&mdash;`, and so on) as they are. Edit files locally with git rather than through tools that rewrite entities.
- Do not edit `.github/workflows/update-videos.yml`.

## Weekly schedule update

The permanent weekly schedule is the grid on `/arena/` (`arena/index.html`, `#schedule`). The homepage keeps a compact strip in `#live`: one status line, the cadence `Mon/Tue/Thu 5:30–7:30 PM CT · Fri 12:00–2:00 PM CT`, and **Full schedule in The Arena**.

| Day | Time |
| --- | --- |
| Monday | 5:30–7:30 PM CT |
| Tuesday | 5:30–7:30 PM CT |
| Thursday | 5:30–7:30 PM CT |
| Friday · Fortnite Friday | 12:00 noon–2:00 PM CT |

1. Change the Arena grid only when FerrousLion approves a permanent schedule change. A one-off cancellation or special does not change the grid; use a notice instead (next section). If the cadence itself changes, also update the homepage cadence line and the next-stream times in `site.js`.
2. Edit only the affected `<li class="card hairline schedule-slot">` entries on `/arena/`.
3. Open a pull request and wait for approval by number and exact head SHA.

The homepage status line in the static HTML is the durable fallback `See the weekly schedule`. That line does not name a calendar day, so it stays correct after the America/Chicago date rolls over. `setupHomepageSchedule()` in `site.js` replaces it with the live status when JavaScript runs: during Mon, Dec 21 through Fri, Dec 25, 2026, `No streams this week — Christmas break. Streams resume Monday, Dec 28.`; otherwise `Next stream:` plus the next America/Chicago slot. During the Mon, Dec 28 through Fri, Jan 1, 2027 override, that live line uses 1:30 PM CT, including Wednesday. After Jan 1, it returns to the standing cadence, such as `Next stream: Monday, Jan 4 · 5:30 PM CT`. There is no live-status source, so the homepage does not show a live label.

The same weekly pass compares the three newest Rumble VODs with the homepage list. The homepage displays only the newest of those three. See [rumble-vods.md](rumble-vods.md).

## Holiday and one-off cancellation notices

Notices are date-gated articles in `index.html`, placed in the homepage schedule strip, inside the block marked `SCHEDULE NOTICE`. The full weekly grid and the standing holiday note stay on `/arena/`.

```html
<article class="card hairline schedule-special" id="schedule-special" data-date="YYYY-MM-DD" hidden>
  <p class="kicker">Schedule change</p>
  <h3>Heading for the notice</h3>
  <p>What changes, and when the regular schedule resumes.</p>
</article>
```

- `data-date` is the last day the notice shows, in America/Chicago, written `YYYY-MM-DD`. For a one-day cancellation it is that day. For a multi-day break it is the last day of the break. The notice hides itself from the next Chicago day on.
- Optional `data-start="YYYY-MM-DD"` is the first Chicago day the notice shows, when it must not appear before an earlier notice ends.
- Several `.schedule-special` articles can sit side by side. Give `id="schedule-special"` to the current notice only.
- `data-kind="override"` marks a schedule change that still has streams. The Arena label stays `Regular schedule` while that notice is visible. A cancellation or break notice without that attribute still sets `On break`.
- The script that shows and hides notices is `setupSpecialStream()` in `site.js`.
- Leave the permanent weekly grid on `/arena/` unchanged.
- Expired notice articles stay hidden. They can be removed in a later approved pull request.
- Thanksgiving Day, Christmas Day, and Easter Sunday are always off (standing note under the Arena grid). The homepage next-stream line skips those days.

## Page structure and navigation

The header has three zones on every page: the FerrousLion crest and `FERROUSLION` on the left (links to the homepage), the centered menu, and an **Admin** button on the right that opens `https://library.ferrouslion.com` in a new tab. On phones and tablets (below 1100px) the top bar shows the crest and name on the left and the menu button on the right, and the Admin link sits at the bottom of the mobile menu.

The centered header menu has eight items on every page:

| Menu item | Target |
| --- | --- |
| Home | `/` (`index.html#top`) |
| About | `index.html#about` |
| The Arena | `/arena/` (`arena/index.html`) |
| The Forge | `/forge/` (`forge/index.html`) |
| Game Day | `/gameday/` (`gameday/index.html`) |
| The Den | `/den/` (`den/index.html`) |
| Store | `/store/` (`store/index.html`) |
| Connect | `index.html#connect` (the footer) |

Pickax and X are no longer in the header. They moved to the homepage hero, where a second row of platform buttons (Rumble channel, Twitch, YouTube, Pickax, X) sits under the Explore FerrousLion / Watch Live / Discover the Music row.

Key files:

- `index.html`: homepage, including the hero, About, Explore, the compact schedule strip, Latest content (`#videos`), a music teaser that links to `/forge/#music`, and The Den. Old `/#music` visits redirect to `/forge/#music`. `#featured` remains an alias on the Latest content block.
- `arena/index.html`: The Arena video catalog (Rumble, Twitch, YouTube).
- `den/index.html`: The Den community gateway page, with the Discord invite.
- `forge/index.html`: The Forge, including the built-in music player at `#music`.
- `gameday/index.html`, `store/index.html`: section pages.
- `404.html`: redirects unknown paths to the homepage.
- `site.js`: header and mobile menu, schedule notices, the homepage schedule strip, the homepage Rumble VOD and YouTube Short, and the Arena catalog.
- `styles.css`: all styling.
- `sitemap.xml`: lists `/`, `/arena/`, `/store/`, `/forge/`, `/gameday/`, and `/den/`. Add a new standalone page here. `robots.txt` points to it.
- `music/catalog.json`: music release data. See [suno-music.md](suno-music.md).

Link rules:

- The hero **Watch Live** button links to `https://rumble.com/user/ferrouslion/live`.
- Every other Rumble link goes to the channel page, `https://rumble.com/user/ferrouslion`.
- The hero **Discover the Music** button and the Forge **Listen Now** button go to `/forge/#music`.

## Video and feed workflows

All workflows are in `.github/workflows/`.

| Workflow file | Name | What it does |
| --- | --- | --- |
| `add-rumble-vod.yml` | Add New Rumble VOD | Manual (`workflow_dispatch`). Adds one Rumble VOD from the values typed in and opens a pull request. Does not contact Rumble and does not merge. |
| `rumble-vod-checks.yml` | Rumble VOD checks | On pull requests that touch `index.html` or `scripts/**`, runs `scripts/rumble_vods/run_checks.sh`. |
| `update-arena-catalog.yml` | Update Arena catalog | Daily at 12:00 UTC and on `workflow_dispatch`. Refreshes `data/arena/twitch.json` and `data/arena/youtube.json`, rewrites the static Arena cards, and opens or updates a pull request from a fresh `arena-catalog/refresh-...` branch, or fast-forwards the open refresh pull request. Does not merge. |
| `arena-catalog-checks.yml` | Arena catalog checks | Runs `scripts/arena_catalog/run_checks.sh` when Arena data, the Arena page, `site.js`, or the Arena scripts change. |
| `music-catalog-checks.yml` | Music catalog checks | Runs `scripts/music_catalog/run_checks.sh` when `music/catalog.json` or the music scripts change. |
| `update-videos.yml` | Update video feeds | Legacy scheduled feed refresh (every 6 hours) for root `videos.json` and `twitch.json`, which it can push to `main`. Leave it untouched. |

Rumble in The Arena is hand-maintained in `data/arena-vods.json`. After a manual Rumble edit, or after editing `#featured-rumble-data`, run `python3 -m scripts.arena_catalog.render_static --root .` so the static cards on `/arena/` and the homepage stay in sync. The Arena catalog checks fail if those cards drift, or if the homepage schedule status is not the durable fallback `See the weekly schedule`. Details: [arena-catalog.md](arena-catalog.md) and [rumble-vods.md](rumble-vods.md).

## Checks before opening a pull request

Run the check scripts locally:

```bash
bash scripts/rumble_vods/run_checks.sh
bash scripts/arena_catalog/run_checks.sh
bash scripts/music_catalog/run_checks.sh
```

Then serve the repository (`python3 -m http.server`) and open each changed page in a browser. Confirm there are no console errors or missing files, the mobile menu opens and closes, and the schedule notice shows only on its dates.
