# Forge music player

The built-in player lives on The Forge at `/forge/#music`. `#forge-music` is an alias for the same section. It plays the album *Forged, Not Born*, then the singles *House on the Hill* and *Selene and Endymion*. Tracks stream from `media.ferrouslion.com` as MP3s and never autoplay. The page does not call Suno, load a Suno player, or run a feed job. The homepage keeps a short teaser that links to `/forge/#music`. Old `/#music` visits redirect to `/forge/#music`. `#selene-and-endymion` selects that single in the player without starting playback.

This note replaces the earlier description of a hand-edited "Albums and songs" Suno card list. That list and its renderer in `site.js` were removed when the on-page player replaced them (PR #20 and PR #21).

Do not add a scraper, an oEmbed call, a proxy, or a client fetch to `suno.com`. Automated discovery stays off. Cover art is a file committed in this repo. Do not hotlink a Suno image.

## Where the player data lives

- `music/catalog.json`: the release record. It supplies the release titles, the track titles, track numbers, durations, and cover art. It is checked by `scripts/music_catalog/` (see `.github/workflows/music-catalog-checks.yml`).
- `forge/index.html`, `<script type="application/json" id="suno-music-data">`: the audio URLs, one per track `id`. The catalog schema has no public audio URL field, so the URLs stay in this block. Each URL must be `https` on `media.ferrouslion.com` with a `/playback/<release>/<track>/<sha256>.mp3` path. Only MP3 audio is used.
- `forge/index.html`, `#music-release`: the player markup. Album tracks keep the cover image `../music/forged-not-born.jpg` (600×600 JPEG). The singles use `../music/house-on-the-hill.jpg` and `../music/selene-and-endymion.jpg`.
- `forge/index.html`, `#music-fallback`: a plain list of MP3 links shown when JavaScript is off.
- The inline script under the player joins every catalog track to the audio URLs by track `id`, in catalog order. It loads `../music/catalog.json` from `/forge/`. If the catalog cannot be loaded, or any track has no valid URL, the player keeps the hand-typed fallback list. While a track plays, the player shows that track's release name and cover.

## Change a track or add one

1. Update the track in `music/catalog.json` (title, `trackNumber`, `durationSeconds`) and run `bash scripts/music_catalog/run_checks.sh`.
2. Add or change the matching `id` and `url` in `#suno-music-data` in `forge/index.html`.
3. Update the `#music-fallback` list so the no-JS links match.
4. For new cover art, commit a file FerrousLion supplies in `music/` with a lowercase hyphenated name, and point the player image at it. Photos on this site are JPEG. Brand marks are PNG. The site does not use WebP, so prefer `.jpg`.
5. Open a pull request. Do not push to `main`.
