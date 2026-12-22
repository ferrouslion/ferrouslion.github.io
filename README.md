# ferrouslion.com

Public homepage for Ferrous Lion. Served by GitHub Pages at [ferrouslion.com](https://ferrouslion.com).

YouTube videos refresh automatically from the channel feed.

The header is the eight-item menu: Home, About, The Arena, The Forge, Game Day, The Den, Store, and Connect. The Arena (`/arena/`) lists Rumble, Twitch, and YouTube recordings. Rumble stays in `data/arena-vods.json`. Twitch and YouTube refresh through a pull request. See [docs/arena-catalog.md](docs/arena-catalog.md). The Videos section (`#videos`) is on the homepage under the stream schedule. The Rumble VOD gallery inside it stays the three newest recordings, in a short list in `index.html`. Edit that block by hand, or run **Add New Rumble VOD** from the Actions tab. The workflow opens a pull request from the values you type in and does not contact Rumble. See [docs/rumble-vods.md](docs/rumble-vods.md).

The Forge player at `/forge/#music` plays Forged, Not Born. Tracks stream from media.ferrouslion.com and do not autoplay. Cover art is a file in this repo. Older `/#music` visits redirect to `/forge/#music`. See [docs/suno-music.md](docs/suno-music.md).

Routine site changes (weekly schedule, holiday notices, page map, and video workflows) are described in [docs/maintenance-runbook.md](docs/maintenance-runbook.md).
