# ferrouslion.com

Public homepage for Ferrous Lion. Served by GitHub Pages at [ferrouslion.com](https://ferrouslion.com).

YouTube videos refresh automatically from the channel feed.

The header is the nine-item menu: Home, About, The Roar, The Music, The Anvil, The Stands, The Den, Store, and Connect. The Roar (`/arena/`) lists Rumble, Twitch, and YouTube recordings, the weekly schedule, and current games. Rumble stays in `data/arena-vods.json`. Twitch and YouTube refresh through a pull request. See [docs/arena-catalog.md](docs/arena-catalog.md). The homepage schedule is a compact strip: one status line, the regular cadence, and a link to the full Arena schedule. The Latest content block (`#videos`) shows the newest Rumble VOD and the newest YouTube Short, including as static cards when JavaScript is off. The Rumble list in `index.html` still keeps the three newest recordings. Edit that block by hand, or run **Add New Rumble VOD** from the Actions tab. The workflow opens a pull request from the values you type in and does not contact Rumble. See [docs/rumble-vods.md](docs/rumble-vods.md).

The Anvil player at `/forge/#music` plays Forged, Not Born, then House on the Hill and Selene and Endymion. Tracks stream from media.ferrouslion.com as MP3s and do not autoplay. Cover art is a file in this repo. Older `/#music` visits redirect to `/forge/#music`. See [docs/suno-music.md](docs/suno-music.md).

Routine site changes (weekly schedule, holiday notices, page map, and video workflows) are described in [docs/maintenance-runbook.md](docs/maintenance-runbook.md).
