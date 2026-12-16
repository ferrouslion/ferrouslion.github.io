const MONTHS = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];

function viewsLabel(views) {
  const n = typeof views === "number" ? views : Number(views);
  if (!Number.isFinite(n) || n < 0) return "";
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(1) + "M views";
  if (n >= 1_000) return (n / 1_000).toFixed(1) + "K views";
  if (n === 1) return "1 view";
  return Math.floor(n) + " views";
}

function formatDate(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return MONTHS[d.getUTCMonth()] + " " + d.getUTCDate() + ", " + d.getUTCFullYear();
}

const CHICAGO_DATE = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/Chicago",
  month: "short",
  day: "numeric",
  year: "numeric",
});

const RUMBLE_CHANNEL = "https://rumble.com/user/ferrouslion";
const PUBLISHED_AT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/;

function formatChicagoDate(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return CHICAGO_DATE.format(d);
}

function validFeedItem(item) {
  if (!item || typeof item !== "object") return null;
  const title = typeof item.title === "string" ? item.title.trim() : "";
  const page = httpsURL(item.url);
  if (!title || !page) return null;
  const published = typeof item.published === "string" ? item.published.trim() : "";
  const publishedTime = new Date(published).getTime();
  const record = {
    title,
    url: page.href,
    published,
    publishedTime: Number.isNaN(publishedTime) ? 0 : publishedTime,
    id: typeof item.id === "string" && item.id.trim() ? item.id.trim() : "",
    views: item.views,
    isShort: item.isShort === true,
    kind: typeof item.kind === "string" ? item.kind : "",
  };
  if (typeof item.thumbnail === "string" && item.thumbnail.trim()) {
    const thumb = httpsURL(item.thumbnail);
    if (thumb) record.thumbnail = thumb.href;
  }
  return record;
}

function prepareFeed(list, limit) {
  if (!Array.isArray(list)) return [];
  const ranked = [];
  list.forEach((raw, index) => {
    const item = validFeedItem(raw);
    if (!item) return;
    item.order = index;
    ranked.push(item);
  });
  ranked.sort((a, b) => b.publishedTime - a.publishedTime || a.order - b.order);
  const seenId = new Set();
  const seenUrl = new Set();
  const unique = [];
  for (const item of ranked) {
    if ((item.id && seenId.has(item.id)) || seenUrl.has(item.url)) continue;
    if (item.id) seenId.add(item.id);
    seenUrl.add(item.url);
    unique.push(item);
    if (unique.length === limit) break;
  }
  return unique;
}

function youtubeMeta(v) {
  const views = viewsLabel(v.views);
  const date = formatDate(v.published);
  if (views && date) return views + " · " + date;
  return views || date;
}

async function loadVideos() {
  const root = document.getElementById("youtube-videos");
  if (!root) return;
  try {
    const res = await fetch("./videos.json", { cache: "no-store" });
    if (!res.ok) throw new Error("no feed");
    const videos = await res.json();
    const items = prepareFeed(videos, 6);
    if (items.length === 0) throw new Error("empty");
    root.replaceChildren(...items.map((v) => feedCard(v, v.isShort ? "Short" : "", youtubeMeta(v))));
  } catch {
    root.replaceChildren(emptyCard("Videos will land here as soon as the feed answers. The full archive lives on YouTube."));
  }
}

function twitchBadge(kind) {
  if (kind === "highlight") return "Highlight";
  if (kind === "upload") return "Upload";
  return "VOD";
}

async function loadTwitch() {
  const root = document.getElementById("twitch-videos");
  if (!root) return;
  try {
    const res = await fetch("./twitch.json", { cache: "no-store" });
    if (!res.ok) throw new Error("no feed");
    const videos = await res.json();
    const items = prepareFeed(videos, 3);
    if (items.length === 0) throw new Error("empty");
    root.replaceChildren(...items.map((v) => feedCard(v, twitchBadge(v.kind), formatDate(v.published))));
  } catch {
    root.replaceChildren(emptyCard("VODs show up here after a stream. Watch live on Twitch in the meantime."));
  }
}

function httpsURL(value) {
  if (typeof value !== "string") return null;
  let url;
  try {
    url = new URL(value.trim());
  } catch {
    return null;
  }
  if (url.protocol !== "https:" || url.username || url.password) return null;
  return url;
}

function rumbleHttpsURL(value) {
  const url = httpsURL(value);
  if (!url || url.hostname !== "rumble.com") return null;
  return url;
}

function validRumbleItem(item) {
  if (!item || typeof item !== "object") return null;
  const id = typeof item.id === "string" ? item.id.trim() : "";
  const title = typeof item.title === "string" ? item.title.trim() : "";
  if (!id || !title) return null;
  const publishedAt = typeof item.publishedAt === "string" ? item.publishedAt.trim() : "";
  if (!PUBLISHED_AT.test(publishedAt)) return null;
  const published = new Date(publishedAt);
  if (Number.isNaN(published.getTime())) return null;
  const watch = rumbleHttpsURL(item.watchUrl);
  if (!watch) return null;
  const record = {
    id,
    title,
    publishedAt,
    publishedTime: published.getTime(),
    watchUrl: watch.href,
  };
  if (Object.prototype.hasOwnProperty.call(item, "thumbnailUrl") && item.thumbnailUrl != null && item.thumbnailUrl !== "") {
    const thumb = httpsURL(item.thumbnailUrl);
    if (!thumb) return null;
    record.thumbnailUrl = thumb.href;
  }
  if (Object.prototype.hasOwnProperty.call(item, "durationSeconds") && item.durationSeconds != null && item.durationSeconds !== "") {
    const duration = item.durationSeconds;
    if (typeof duration !== "number" || !Number.isFinite(duration) || duration < 0) return null;
    record.durationSeconds = duration;
  }
  return record;
}

function playGlyph() {
  const wrap = document.createElement("span");
  wrap.className = "play";
  wrap.setAttribute("aria-hidden", "true");
  const bubble = document.createElement("span");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("width", "20");
  svg.setAttribute("height", "20");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "currentColor");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", "M8 5v14l11-7z");
  svg.append(path);
  bubble.append(svg);
  wrap.append(bubble);
  return wrap;
}

function rumbleCard(item) {
  const li = document.createElement("li");
  const link = document.createElement("a");
  link.className = "card video-card hairline hairline-hover rumble-card";
  link.href = item.watchUrl;
  link.target = "_blank";
  link.rel = "noopener noreferrer";

  const thumb = document.createElement("div");
  thumb.className = "video-thumb";
  if (item.thumbnailUrl) {
    const img = document.createElement("img");
    img.alt = "";
    img.loading = "lazy";
    img.decoding = "async";
    img.addEventListener("error", () => {
      thumb.classList.add("is-fallback");
      img.remove();
    });
    img.src = item.thumbnailUrl;
    thumb.append(img);
  } else {
    thumb.classList.add("is-fallback");
  }
  thumb.append(playGlyph());

  const meta = document.createElement("div");
  meta.className = "video-meta";
  const title = document.createElement("h3");
  title.textContent = item.title;
  const dateP = document.createElement("p");
  const time = document.createElement("time");
  time.dateTime = item.publishedAt;
  time.textContent = formatChicagoDate(item.publishedAt);
  dateP.append(time);
  const action = document.createElement("p");
  action.className = "rumble-watch";
  action.textContent = "Watch on Rumble";
  meta.append(title, dateP, action);

  link.append(thumb, meta);
  li.append(link);
  return li;
}

function rumbleEmpty(channelUrl) {
  const li = document.createElement("li");
  li.className = "card hairline rumble-empty";
  const note = document.createElement("p");
  note.textContent = "No Rumble videos to show yet.";
  const link = document.createElement("a");
  link.href = channelUrl;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = "Visit Rumble channel";
  li.append(note, link);
  return li;
}

function loadFeaturedRumble() {
  const root = document.getElementById("featured-rumble");
  if (!root) return;
  const dataEl = document.getElementById("featured-rumble-data");
  const channelLink = document.getElementById("rumble-channel-link");
  let channelUrl = RUMBLE_CHANNEL;
  let items = [];
  if (dataEl) {
    try {
      const data = JSON.parse(dataEl.textContent);
      if (data && typeof data === "object" && !Array.isArray(data)) {
        const channel = rumbleHttpsURL(data.channelUrl);
        if (channel) channelUrl = channel.href;
        if (Array.isArray(data.items)) items = data.items.map(validRumbleItem).filter(Boolean);
      }
    } catch {
      items = [];
    }
  }
  if (channelLink) channelLink.href = channelUrl;
  items.sort((a, b) => b.publishedTime - a.publishedTime || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  const seenId = new Set();
  const seenUrl = new Set();
  const unique = [];
  for (const item of items) {
    if (seenId.has(item.id) || seenUrl.has(item.watchUrl)) continue;
    seenId.add(item.id);
    seenUrl.add(item.watchUrl);
    unique.push(item);
  }
  const shown = unique.slice(0, 3);
  root.replaceChildren(...(shown.length ? shown.map(rumbleCard) : [rumbleEmpty(channelUrl)]));
}

function setFeaturedText(el, text) {
  if (!el || typeof text !== "string" || !text.trim()) return;
  el.textContent = text;
}

function newestFeaturedRumbleTitle() {
  const dataEl = document.getElementById("featured-rumble-data");
  if (!dataEl) return "";
  let items = [];
  try {
    const data = JSON.parse(dataEl.textContent);
    if (data && typeof data === "object" && !Array.isArray(data) && Array.isArray(data.items)) {
      items = data.items.map(validRumbleItem).filter(Boolean);
    }
  } catch {
    return "";
  }
  items.sort((a, b) => b.publishedTime - a.publishedTime || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  const seenId = new Set();
  const seenUrl = new Set();
  for (const item of items) {
    if (seenId.has(item.id) || seenUrl.has(item.watchUrl)) continue;
    seenId.add(item.id);
    seenUrl.add(item.watchUrl);
    return item.title;
  }
  return "";
}

function featuredAlbumLine(release) {
  if (!release || release.releaseKind !== "album" || !Array.isArray(release.tracks)) return "";
  const rows = [];
  for (let index = 0; index < release.tracks.length; index++) {
    const track = release.tracks[index];
    if (!track || typeof track !== "object") return "";
    if (track.example === true) continue;
    const title = typeof track.title === "string" ? track.title.trim() : "";
    const number = track.trackNumber;
    if (!title || typeof number !== "number" || !Number.isInteger(number) || number < 1) return "";
    rows.push({ title, number, index });
  }
  if (!rows.length) return "";
  rows.sort((a, b) => a.number - b.number || a.index - b.index);
  return "Album on the site player: " + rows.map((row) => row.title).join(", ") + ".";
}

async function loadFeaturedYoutubeTitle(titleEl) {
  if (!titleEl) return;
  try {
    const res = await fetch("./videos.json", { cache: "no-store" });
    if (!res.ok) return;
    const videos = await res.json();
    const items = prepareFeed(videos, 1);
    const title = items[0] && items[0].title;
    setFeaturedText(titleEl, title);
  } catch {
    // Hand-typed card text stays.
  }
}

async function loadFeaturedMusic(titleEl, noteEl) {
  try {
    const res = await fetch("./music/catalog.json", { cache: "no-store" });
    if (!res.ok) return;
    const catalog = await res.json();
    if (!catalog || typeof catalog !== "object" || Array.isArray(catalog) || !Array.isArray(catalog.releases)) return;
    let release = null;
    for (const row of catalog.releases) {
      if (!row || typeof row !== "object" || row.status !== "published") continue;
      if (typeof row.title !== "string" || !row.title.trim()) continue;
      release = row;
      break;
    }
    if (!release) return;
    setFeaturedText(titleEl, release.title.trim());
    const line = featuredAlbumLine(release);
    if (line) setFeaturedText(noteEl, line);
  } catch {
    // Hand-typed card text stays.
  }
}

// Homepage Featured row. Each card keeps its hand-typed text when that
// source is missing or invalid. Pages without #featured do nothing.
async function loadFeaturedRow() {
  if (!document.getElementById("featured")) return;
  try {
    setFeaturedText(document.getElementById("featured-vod-title"), newestFeaturedRumbleTitle());
    await Promise.all([
      loadFeaturedYoutubeTitle(document.getElementById("featured-youtube-title")),
      loadFeaturedMusic(document.getElementById("featured-music-title"), document.getElementById("featured-music-note")),
    ]);
  } catch {
    // Hand-typed card text stays.
  }
}

const SUNO_HOSTS = new Set(["suno.com", "www.suno.com"]);

function sunoHttpsURL(value) {
  const url = httpsURL(value);
  if (!url || !SUNO_HOSTS.has(url.hostname.toLowerCase())) return null;
  return url;
}

function musicArtPath(value) {
  if (typeof value !== "string") return null;
  const path = value.trim();
  if (!path || path.includes("\\") || path.includes("..") || path.includes("//")) return null;
  if (!/^(?:\.\/|\/)[A-Za-z0-9._/-]+$/.test(path)) return null;
  if (!/\.(?:jpe?g|png|webp)$/i.test(path)) return null;
  return path;
}

function musicInitials(title) {
  const words = title.replace(/[^A-Za-z0-9]+/g, " ").trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return "FL";
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return (words[0][0] + words[1][0]).toUpperCase();
}

function musicPlaceholder(title) {
  const tile = document.createElement("div");
  tile.className = "music-placeholder";
  tile.setAttribute("aria-hidden", "true");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", "36");
  svg.setAttribute("height", "36");
  svg.setAttribute("fill", "currentColor");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", "M12 3v10.55A4 4 0 1 0 14 17V7h4V3h-6z");
  svg.append(path);
  const initials = document.createElement("span");
  initials.className = "music-initials";
  initials.textContent = musicInitials(title);
  tile.append(svg, initials);
  return tile;
}

function validMusicItem(item) {
  if (!item || typeof item !== "object") return null;
  const id = typeof item.id === "string" ? item.id.trim() : "";
  const title = typeof item.title === "string" ? item.title.trim() : "";
  const type = typeof item.type === "string" ? item.type.trim().toLowerCase() : "";
  if (!id || !title || (type !== "album" && type !== "song")) return null;
  const page = sunoHttpsURL(item.url);
  if (!page) return null;
  const record = { id, title, type, url: page.href };
  if (Object.prototype.hasOwnProperty.call(item, "artUrl") && item.artUrl != null && item.artUrl !== "") {
    const art = musicArtPath(item.artUrl);
    if (art) record.artUrl = art;
  }
  if (typeof item.alt === "string" && item.alt.trim()) record.alt = item.alt.trim();
  if (typeof item.note === "string" && item.note.trim()) record.note = item.note.trim();
  return record;
}

function musicCard(item) {
  const li = document.createElement("li");
  const link = document.createElement("a");
  link.className = "card video-card hairline hairline-hover music-card";
  link.href = item.url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  const kind = item.type === "album" ? "album" : "song";
  const kindLabel = item.type === "album" ? "Album" : "Song";
  let label = item.title + ", " + kind + ". ";
  if (item.note) label += item.note + " ";
  label += "Listen on Suno (opens in a new tab)";
  link.setAttribute("aria-label", label);

  const art = document.createElement("div");
  art.className = "music-art";
  if (item.artUrl) {
    const img = document.createElement("img");
    img.alt = item.alt || item.title + " cover";
    img.width = 600;
    img.height = 600;
    img.loading = "lazy";
    img.decoding = "async";
    img.addEventListener("error", () => {
      img.remove();
      art.append(musicPlaceholder(item.title));
    });
    img.src = item.artUrl;
    art.append(img);
  } else {
    art.append(musicPlaceholder(item.title));
  }

  const meta = document.createElement("div");
  meta.className = "video-meta";
  const title = document.createElement("h3");
  title.textContent = item.title;
  const typeP = document.createElement("p");
  typeP.className = "music-type";
  typeP.textContent = kindLabel;
  meta.append(title, typeP);
  if (item.note) {
    const noteP = document.createElement("p");
    noteP.className = "music-note";
    noteP.textContent = item.note;
    meta.append(noteP);
  }
  const action = document.createElement("p");
  action.className = "music-listen";
  action.textContent = "Listen on Suno";
  meta.append(action);

  link.append(art, meta);
  li.append(link);
  return li;
}

function musicEmpty(profileUrl) {
  const li = document.createElement("li");
  li.className = "card hairline music-empty";
  const note = document.createElement("p");
  note.textContent = "No music to show yet. Albums and songs will appear here once they are added.";
  li.append(note);
  if (profileUrl) {
    const link = document.createElement("a");
    link.href = profileUrl;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "Open Suno profile";
    link.setAttribute("aria-label", "Open Suno profile (opens in a new tab)");
    li.append(link);
  }
  return li;
}

function loadSunoMusic() {
  const root = document.getElementById("suno-music");
  if (!root) return;
  const dataEl = document.getElementById("suno-music-data");
  const actions = document.getElementById("suno-music-actions");
  let profileUrl = null;
  let items = [];
  if (dataEl) {
    try {
      const data = JSON.parse(dataEl.textContent);
      if (data && typeof data === "object" && !Array.isArray(data)) {
        if (data.profileUrl != null && data.profileUrl !== "") {
          const profile = sunoHttpsURL(data.profileUrl);
          if (profile) profileUrl = profile.href;
        }
        if (Array.isArray(data.items)) items = data.items.map(validMusicItem).filter(Boolean);
      }
    } catch {
      items = [];
    }
  }
  if (actions) actions.replaceChildren();
  if (actions && profileUrl) {
    const link = document.createElement("a");
    link.className = "btn btn-outline btn-sm";
    link.href = profileUrl;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "Suno profile";
    link.setAttribute("aria-label", "Suno profile (opens in a new tab)");
    actions.append(link);
  }
  root.replaceChildren(...(items.length ? items.map(musicCard) : [musicEmpty(profileUrl)]));
}

function chicagoDateKey(now) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Chicago",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

function setupSpecialStream() {
  const today = chicagoDateKey(new Date());
  document.querySelectorAll(".schedule-special").forEach((slot) => {
    const eventDay = slot.getAttribute("data-date") || "";
    if (!/^\d{4}-\d{2}-\d{2}$/.test(eventDay)) return;
    const startDay = slot.getAttribute("data-start") || "";
    if (startDay && !/^\d{4}-\d{2}-\d{2}$/.test(startDay)) return;
    if (startDay && today < startDay) return;
    if (today <= eventDay) slot.hidden = false;
  });
}

function feedCard(v, badge, meta) {
  const li = document.createElement("li");
  const link = document.createElement("a");
  link.className = "card video-card hairline hairline-hover";
  link.href = v.url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";

  const thumb = document.createElement("div");
  thumb.className = "video-thumb";
  if (v.thumbnail) {
    const img = document.createElement("img");
    img.alt = "";
    img.loading = "lazy";
    img.decoding = "async";
    img.addEventListener("error", () => {
      thumb.classList.add("is-fallback");
      img.remove();
    });
    img.src = v.thumbnail;
    thumb.append(img);
  } else {
    thumb.classList.add("is-fallback");
  }
  thumb.append(playGlyph());
  if (badge) {
    const tag = document.createElement("span");
    tag.className = "tag";
    tag.textContent = badge;
    thumb.append(tag);
  }

  const metaDiv = document.createElement("div");
  metaDiv.className = "video-meta";
  const title = document.createElement("h3");
  title.textContent = v.title;
  const metaP = document.createElement("p");
  metaP.textContent = meta;
  metaDiv.append(title, metaP);
  link.append(thumb, metaDiv);
  li.append(link);
  return li;
}

function emptyCard(text) {
  const li = document.createElement("li");
  li.className = "card hairline feed-empty";
  const note = document.createElement("p");
  note.textContent = text;
  li.append(note);
  return li;
}

// Arena page only (#rumble, #twitch, #youtube). Homepage galleries do not use these nodes.
const ARENA_PAGE_SIZE = 12;

const ARENA_SPECS = {
  rumble: {
    name: "Rumble",
    watch: "Watch on Rumble",
    empty: "No Rumble videos to show yet.",
    failed: "The Rumble catalog could not be loaded.",
  },
  twitch: {
    name: "Twitch",
    watch: "Watch on Twitch",
    empty: "No Twitch videos to show yet. Past broadcasts are only available for a limited time.",
    failed: "The Twitch catalog could not be loaded.",
  },
  youtube: {
    name: "YouTube",
    watch: "Watch on YouTube",
    empty: "No YouTube videos to show yet.",
    failed: "The YouTube catalog could not be loaded.",
  },
};

const CHICAGO_CATALOG = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/Chicago",
  month: "short",
  day: "numeric",
  year: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

function formatCatalogDate(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return CHICAGO_CATALOG.format(d) + " CT";
}

function formatDuration(seconds) {
  if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds < 0) return "";
  const total = Math.round(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  const parts = [];
  if (hours) parts.push(hours + "h");
  if (minutes) parts.push(minutes + "m");
  if (secs || parts.length === 0) parts.push(secs + "s");
  return parts.join(" ");
}

function arenaBadge(platform, kind) {
  if (platform === "twitch") {
    if (kind === "archive") return "Past broadcast";
    if (kind === "highlight") return "Highlight";
    if (kind === "upload") return "Upload";
    return "";
  }
  if (platform === "youtube") {
    if (kind === "short") return "Short";
    if (kind === "live") return "Live replay";
    return "";
  }
  return "";
}

function catalogChannel(platform, value, fallback) {
  const url = httpsURL(typeof value === "string" ? value : "");
  if (!url) return fallback;
  const host = url.hostname.toLowerCase();
  if (platform === "rumble" && host === "rumble.com") return url.href;
  if (platform === "twitch" && (host === "twitch.tv" || host === "www.twitch.tv")) return url.href;
  if (platform === "youtube" && (host === "youtube.com" || host === "www.youtube.com" || host === "youtu.be")) return url.href;
  return fallback;
}

function youtubeWatchURL(value, id) {
  const url = httpsURL(value);
  if (!url) return null;
  const host = url.hostname.toLowerCase();
  if (host === "youtu.be") {
    const pathId = url.pathname.replace(/^\//, "").split("/")[0];
    return pathId === id ? url : null;
  }
  if (host !== "www.youtube.com" && host !== "youtube.com") return null;
  const parts = url.pathname.split("/").filter(Boolean);
  if (parts[0] === "shorts" && parts[1] === id) return url;
  if (parts[0] === "watch" && url.searchParams.get("v") === id) return url;
  return null;
}

function twitchWatchURL(value, id) {
  const url = httpsURL(value);
  if (!url) return null;
  const host = url.hostname.toLowerCase();
  if (host !== "www.twitch.tv" && host !== "twitch.tv") return null;
  const parts = url.pathname.split("/").filter(Boolean);
  if (parts[0] === "videos" && parts[1] === id) return url;
  return null;
}

function validCatalogItem(item, platform) {
  if (platform === "rumble") return validRumbleItem(item);
  if (!item || typeof item !== "object") return null;
  const id = typeof item.id === "string" ? item.id.trim() : "";
  const title = typeof item.title === "string" ? item.title.trim() : "";
  if (!id || !title) return null;
  const publishedAt = typeof item.publishedAt === "string" ? item.publishedAt.trim() : "";
  if (!PUBLISHED_AT.test(publishedAt)) return null;
  const published = new Date(publishedAt);
  if (Number.isNaN(published.getTime())) return null;
  const watch = platform === "twitch" ? twitchWatchURL(item.watchUrl, id) : youtubeWatchURL(item.watchUrl, id);
  if (!watch) return null;
  const allowed = platform === "twitch"
    ? { archive: true, highlight: true, upload: true }
    : { video: true, live: true, short: true };
  const kind = typeof item.kind === "string" ? item.kind : "";
  if (!allowed[kind]) return null;
  const record = {
    id,
    title,
    publishedAt,
    publishedTime: published.getTime(),
    watchUrl: watch.href,
    kind,
  };
  if (Object.prototype.hasOwnProperty.call(item, "thumbnailUrl") && item.thumbnailUrl != null && item.thumbnailUrl !== "") {
    const thumb = httpsURL(item.thumbnailUrl);
    if (!thumb) return null;
    record.thumbnailUrl = thumb.href;
  }
  if (Object.prototype.hasOwnProperty.call(item, "durationSeconds") && item.durationSeconds != null && item.durationSeconds !== "") {
    const duration = item.durationSeconds;
    if (typeof duration !== "number" || !Number.isFinite(duration) || duration < 0) return null;
    record.durationSeconds = duration;
  }
  return record;
}

function arenaCard(item, spec, platform) {
  const li = document.createElement("li");
  const link = document.createElement("a");
  link.className = "card video-card hairline hairline-hover rumble-card";
  link.href = item.watchUrl;
  link.target = "_blank";
  link.rel = "noopener noreferrer";

  const thumb = document.createElement("div");
  thumb.className = "video-thumb";
  if (item.thumbnailUrl) {
    const img = document.createElement("img");
    img.alt = "Thumbnail for " + item.title;
    img.width = 640;
    img.height = 360;
    img.loading = "lazy";
    img.decoding = "async";
    img.addEventListener("error", () => {
      thumb.classList.add("is-fallback");
      img.remove();
    });
    img.src = item.thumbnailUrl;
    thumb.append(img);
  } else {
    thumb.classList.add("is-fallback");
  }
  thumb.append(playGlyph());
  const badge = arenaBadge(platform, item.kind);
  if (badge) {
    const tag = document.createElement("span");
    tag.className = "tag";
    tag.textContent = badge;
    thumb.append(tag);
  }

  const meta = document.createElement("div");
  meta.className = "video-meta";
  const title = document.createElement("h3");
  title.textContent = item.title;
  const facts = document.createElement("p");
  facts.className = "arena-facts";
  const time = document.createElement("time");
  time.dateTime = item.publishedAt;
  time.textContent = formatCatalogDate(item.publishedAt);
  facts.append(time);
  const durationLabel = formatDuration(item.durationSeconds);
  if (durationLabel) {
    const sep = document.createElement("span");
    sep.setAttribute("aria-hidden", "true");
    sep.textContent = "·";
    const duration = document.createElement("span");
    duration.className = "arena-duration";
    const durationName = document.createElement("span");
    durationName.className = "sr-only";
    durationName.textContent = "Duration ";
    duration.append(durationName, document.createTextNode(durationLabel));
    facts.append(sep, duration);
  }
  const action = document.createElement("p");
  action.className = "rumble-watch";
  action.append(document.createTextNode(spec.watch));
  const opened = document.createElement("span");
  opened.className = "sr-only";
  opened.textContent = " (opens in a new tab)";
  action.append(opened);
  meta.append(title, facts, action);
  link.append(thumb, meta);
  li.append(link);
  return li;
}

function arenaEmpty(message, channelUrl, channelLabel) {
  const li = document.createElement("li");
  li.className = "card hairline rumble-empty arena-empty";
  const note = document.createElement("p");
  note.textContent = message;
  const link = document.createElement("a");
  link.href = channelUrl;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.append(document.createTextNode(channelLabel));
  const opened = document.createElement("span");
  opened.className = "sr-only";
  opened.textContent = " (opens in a new tab)";
  link.append(opened);
  li.append(note, link);
  return li;
}

function uniqueCatalog(items) {
  items.sort((a, b) => b.publishedTime - a.publishedTime || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  const seenId = new Set();
  const seenUrl = new Set();
  const unique = [];
  for (const item of items) {
    if (seenId.has(item.id) || seenUrl.has(item.watchUrl)) continue;
    seenId.add(item.id);
    seenUrl.add(item.watchUrl);
    unique.push(item);
  }
  return unique;
}

async function loadArenaSection(root) {
  const platform = root.getAttribute("data-arena-platform");
  const spec = ARENA_SPECS[platform];
  if (!spec) return;
  const fallback = root.getAttribute("data-channel") || "";
  let channelUrl = catalogChannel(platform, fallback, fallback);
  const channelLabel = spec.name + " channel";
  const countEl = document.getElementById(root.getAttribute("data-count") || "");
  const moreBtn = document.getElementById(root.getAttribute("data-more") || "");
  let items = [];
  let failed = false;
  try {
    const dataUrl = root.getAttribute("data-catalog");
    if (!dataUrl) throw new Error("missing catalog");
    const res = await fetch(dataUrl, { cache: "no-store" });
    if (!res.ok) throw new Error(String(res.status));
    const data = await res.json();
    if (!data || typeof data !== "object" || Array.isArray(data) || !Array.isArray(data.items)) {
      throw new Error("invalid catalog");
    }
    channelUrl = catalogChannel(platform, data.channelUrl, channelUrl);
    items = data.items.map((item) => validCatalogItem(item, platform)).filter(Boolean);
  } catch {
    failed = true;
    items = [];
  }
  const unique = failed ? [] : uniqueCatalog(items);
  if (countEl) {
    countEl.textContent = !failed && unique.length
      ? (unique.length === 1 ? "1 video" : unique.length + " videos")
      : "";
  }
  if (!unique.length) {
    root.setAttribute("aria-live", "polite");
    root.replaceChildren(arenaEmpty(failed ? spec.failed : spec.empty, channelUrl, channelLabel));
    if (moreBtn) moreBtn.hidden = true;
    root.setAttribute("aria-busy", "false");
    return;
  }
  root.setAttribute("aria-live", "off");
  let shown = Math.min(ARENA_PAGE_SIZE, unique.length);
  const paint = () => {
    root.replaceChildren(...unique.slice(0, shown).map((item) => arenaCard(item, spec, platform)));
    if (!moreBtn) return;
    const remaining = unique.length - shown;
    if (remaining > 0) {
      moreBtn.hidden = false;
      moreBtn.textContent = "Show more";
      moreBtn.setAttribute("aria-label", "Show more " + spec.name + " videos, " + remaining + " remaining");
    } else {
      moreBtn.hidden = true;
    }
  };
  if (moreBtn && moreBtn.dataset.bound !== "true") {
    moreBtn.dataset.bound = "true";
    moreBtn.addEventListener("click", () => {
      const before = shown;
      shown = Math.min(unique.length, shown + ARENA_PAGE_SIZE);
      paint();
      const next = root.querySelectorAll("a")[before];
      if (next) next.focus();
    });
  }
  paint();
  root.setAttribute("aria-busy", "false");
}

function loadArenaCatalog() {
  document.querySelectorAll("[data-arena-platform]").forEach((root) => {
    loadArenaSection(root);
  });
}

function setupHeader() {
  const header = document.querySelector(".header");
  const toggle = document.querySelector(".menu-btn");
  const onScroll = () => header.classList.toggle("is-scrolled", window.scrollY > 12);
  onScroll();
  window.addEventListener("scroll", onScroll, { passive: true });
  toggle?.addEventListener("click", () => {
    const open = header.classList.toggle("is-open");
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    toggle.setAttribute("aria-label", open ? "Close menu" : "Open menu");
    document.body.style.overflow = open ? "hidden" : "";
  });
  header.querySelectorAll(".nav-mobile a").forEach((a) => {
    a.addEventListener("click", () => {
      header.classList.remove("is-open");
      toggle?.setAttribute("aria-expanded", "false");
      toggle?.setAttribute("aria-label", "Open menu");
      document.body.style.overflow = "";
    });
  });
}

function setupTikTok() {
  const host = document.getElementById("tiktok-embed");
  if (!host) return;
  const script = document.createElement("script");
  script.src = "https://www.tiktok.com/embed.js";
  script.async = true;
  document.body.appendChild(script);
}

setupHeader();
setupSpecialStream();
loadVideos();
loadFeaturedRumble();
loadFeaturedRow();
loadArenaCatalog();
loadSunoMusic();
loadTwitch();
setupTikTok();
