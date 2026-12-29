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

function latestYoutubeShort(list) {
  if (!Array.isArray(list)) return null;
  const shorts = list.filter((item) => item && item.isShort === true);
  return prepareFeed(shorts, 1)[0] || null;
}

function homepageListHasContent(root) {
  return root.querySelector("a.video-card, .rumble-empty, .feed-empty") !== null;
}

async function loadVideos() {
  const root = document.getElementById("youtube-videos");
  if (!root) return;
  try {
    const res = await fetch("./videos.json", { cache: "no-store" });
    if (!res.ok) throw new Error("no feed");
    const videos = await res.json();
    const item = latestYoutubeShort(videos);
    if (!item) {
      root.replaceChildren(emptyCard("No YouTube Short to show yet."));
      return;
    }
    root.replaceChildren(feedCard(item, "Short", youtubeMeta(item)));
  } catch {
    if (!homepageListHasContent(root)) {
      root.replaceChildren(emptyCard("No YouTube Short to show yet."));
    }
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
  note.textContent = "No Rumble video to show yet.";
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
  let parsed = false;
  if (dataEl) {
    try {
      const data = JSON.parse(dataEl.textContent);
      if (data && typeof data === "object" && !Array.isArray(data)) {
        const channel = rumbleHttpsURL(data.channelUrl);
        if (channel) channelUrl = channel.href;
        if (Array.isArray(data.items)) {
          items = data.items.map(validRumbleItem).filter(Boolean);
          parsed = true;
        }
      }
    } catch {
      parsed = false;
      items = [];
    }
  }
  if (channelLink) channelLink.href = channelUrl;
  if (!parsed) {
    if (!homepageListHasContent(root)) root.replaceChildren(rumbleEmpty(channelUrl));
    return;
  }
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
  const shown = unique.slice(0, 1);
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

// Homepage video block replaced the Featured row. Keep the helpers unused
// unless those title nodes return.
async function loadFeaturedRow() {
  if (!document.getElementById("featured-vod-title")) return;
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
    const active = !(startDay && today < startDay) && today <= eventDay;
    slot.hidden = !active;
  });
  const scheduleStatus = document.getElementById("arena-schedule-status");
  if (scheduleStatus) {
    const onBreak = Array.from(document.querySelectorAll(".schedule-special")).some((slot) => {
      if (slot.hidden) return false;
      return (slot.getAttribute("data-kind") || "") !== "override";
    });
    scheduleStatus.textContent = onBreak ? "On break" : "Regular schedule";
  }
}

const CHRISTMAS_BREAK_START = "2026-12-21";
const CHRISTMAS_BREAK_END = "2026-12-25";
const CHRISTMAS_BREAK_LINE = "No streams this week \u2014 Christmas break. Streams resume Monday, Dec 28.";
const STREAM_SLOTS = {
  Monday: { startHour: 17, startMinute: 30, endHour: 19, endMinute: 30, timeLabel: "5:30 PM" },
  Tuesday: { startHour: 17, startMinute: 30, endHour: 19, endMinute: 30, timeLabel: "5:30 PM" },
  Thursday: { startHour: 17, startMinute: 30, endHour: 19, endMinute: 30, timeLabel: "5:30 PM" },
  Friday: { startHour: 12, startMinute: 0, endHour: 14, endMinute: 0, timeLabel: "12:00 PM" },
};
const OVERRIDE_START = "2026-12-28";
const OVERRIDE_END = "2027-01-01";
const OVERRIDE_TIME_LABEL = "1:30 PM";
const OVERRIDE_WEEKDAYS = {
  Monday: true,
  Tuesday: true,
  Wednesday: true,
  Thursday: true,
  Friday: true,
};

function chicagoClock(now) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/Chicago",
    weekday: "long",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(now);
  const map = {};
  parts.forEach((part) => {
    map[part.type] = part.value;
  });
  return {
    weekday: map.weekday,
    month: map.month,
    day: Number(map.day),
    hour: Number(map.hour),
    minute: Number(map.minute),
    dateKey: chicagoDateKey(now),
  };
}

function chicagoDayAfter(dateKey, days) {
  const bits = dateKey.split("-").map(Number);
  return chicagoDateKey(new Date(Date.UTC(bits[0], bits[1] - 1, bits[2] + days, 18, 0, 0)));
}

function easterSundayKey(year) {
  const a = year % 19;
  const b = Math.floor(year / 100);
  const c = year % 100;
  const d = Math.floor(b / 4);
  const e = b % 4;
  const f = Math.floor((b + 8) / 25);
  const g = Math.floor((b - f + 1) / 3);
  const h = (19 * a + b - d - g + 15) % 30;
  const i = Math.floor(c / 4);
  const k = c % 4;
  const l = (32 + 2 * e + 2 * i - h - k) % 7;
  const m = Math.floor((a + 11 * h + 22 * l) / 451);
  const month = Math.floor((h + l - 7 * m + 114) / 31);
  const day = ((h + l - 7 * m + 114) % 31) + 1;
  return year + "-" + String(month).padStart(2, "0") + "-" + String(day).padStart(2, "0");
}

function thanksgivingKey(year) {
  const novemberFirst = chicagoClock(new Date(Date.UTC(year, 10, 1, 18, 0, 0)));
  const weekdayIndex = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"].indexOf(novemberFirst.weekday);
  const firstThursday = weekdayIndex <= 4 ? 1 + (4 - weekdayIndex) : 1 + (11 - weekdayIndex);
  const day = firstThursday + 21;
  return year + "-11-" + String(day).padStart(2, "0");
}

function isAlwaysOffDay(dateKey) {
  const year = Number(dateKey.slice(0, 4));
  if (dateKey.slice(5) === "12-25") return true;
  if (dateKey === easterSundayKey(year)) return true;
  if (dateKey === thanksgivingKey(year)) return true;
  return false;
}

function nextHomepageStream(now) {
  const today = chicagoClock(now);
  for (let offset = 0; offset < 21; offset++) {
    const dateKey = offset === 0 ? today.dateKey : chicagoDayAfter(today.dateKey, offset);
    if (dateKey >= CHRISTMAS_BREAK_START && dateKey <= CHRISTMAS_BREAK_END) continue;
    if (isAlwaysOffDay(dateKey)) continue;
    const stamp = chicagoClock(new Date(Date.UTC(
      Number(dateKey.slice(0, 4)),
      Number(dateKey.slice(5, 7)) - 1,
      Number(dateKey.slice(8, 10)),
      18,
      0,
      0
    )));
    if (dateKey >= OVERRIDE_START && dateKey <= OVERRIDE_END) {
      if (!OVERRIDE_WEEKDAYS[stamp.weekday]) continue;
      return stamp.weekday + ", " + stamp.month + " " + stamp.day + " \u00b7 " + OVERRIDE_TIME_LABEL + " CT";
    }
    const slot = STREAM_SLOTS[stamp.weekday];
    if (!slot) continue;
    if (offset === 0) {
      const minutesNow = today.hour * 60 + today.minute;
      const endMinutes = slot.endHour * 60 + slot.endMinute;
      if (minutesNow >= endMinutes) continue;
    }
    return stamp.weekday + ", " + stamp.month + " " + stamp.day + " \u00b7 " + slot.timeLabel + " CT";
  }
  return "";
}

function setupHomepageSchedule() {
  const status = document.getElementById("home-schedule-status");
  if (!status) return;
  const today = chicagoDateKey(new Date());
  if (today >= CHRISTMAS_BREAK_START && today <= CHRISTMAS_BREAK_END) {
    status.textContent = CHRISTMAS_BREAK_LINE;
    return;
  }
  const next = nextHomepageStream(new Date());
  if (next) status.textContent = "Next stream: " + next;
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
    img.width = 640;
    img.height = 360;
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
  const staticCards = root.querySelectorAll("a.video-card, .arena-empty").length > 0;
  if (failed) {
    if (!staticCards) {
      if (countEl) countEl.textContent = "";
      root.setAttribute("aria-live", "polite");
      root.replaceChildren(arenaEmpty(spec.failed, channelUrl, channelLabel));
      if (moreBtn) moreBtn.hidden = true;
    }
    root.setAttribute("aria-busy", "false");
    return;
  }
  if (countEl) {
    countEl.textContent = unique.length
      ? (unique.length === 1 ? "1 video" : unique.length + " videos")
      : "";
  }
  if (!unique.length) {
    root.setAttribute("aria-live", "polite");
    root.replaceChildren(arenaEmpty(spec.empty, channelUrl, channelLabel));
    if (moreBtn) moreBtn.hidden = true;
    root.setAttribute("aria-busy", "false");
    return;
  }
  root.setAttribute("aria-live", "off");
  let shown = Math.min(ARENA_PAGE_SIZE, unique.length);
  const paint = () => {
    const nextCards = unique.slice(0, shown).map((item) => arenaCard(item, spec, platform));
    root.replaceChildren(...nextCards);
    if (!moreBtn) return;
    const remaining = unique.length - shown;
    if (remaining > 0) {
      moreBtn.hidden = false;
      moreBtn.textContent = "Show more " + spec.name + " videos";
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
    loadArenaSection(root).catch(() => {
      root.setAttribute("aria-busy", "false");
    });
  });
}

const GAME_STATS_ORDER = ["fortnite", "wow-forever", "enshrouded", "ff1-pixel-remaster"];
const GAME_STATS_HEADINGS = {
  fortnite: "arena-game-fortnite",
  "wow-forever": "arena-game-wow",
  enshrouded: "arena-game-enshrouded",
  "ff1-pixel-remaster": "arena-game-ff1",
};
const GAME_STATS_TITLES = {
  fortnite: "Fortnite",
  "wow-forever": "World of Warcraft: Forever",
  enshrouded: "Enshrouded",
  "ff1-pixel-remaster": "Final Fantasy I (Pixel Remaster)",
};
const GAME_MODE_ORDER = ["solo", "duo", "squad", "ltm"];
const GAME_MODE_LABELS = { solo: "Solo", duo: "Duo", squad: "Squad", ltm: "LTM" };
const EPIC_ACCOUNT_ID = /(?:^|[^0-9a-fA-F])[0-9a-fA-F]{32}(?:[^0-9a-fA-F]|$)/;
const WOW_PROFILE_URL = "https://worldofwarcraft.blizzard.com/en-us/forever/us/armory/character/egil-strongbow";
const WOW_OMITTED_KEYS = {
  item_level: true,
  itemlevel: true,
  hours_played: true,
  achievements: true,
  dungeons: true,
  raids: true,
  legacy: true,
  legacy_points: true,
  legacy_tree: true,
  legacy_tree_points: true,
};

function gameStatsText(value) {
  return typeof value === "string" && value.trim() === value && value.length > 0 && value.length <= 500;
}

function gameStatsNumber(value, integer) {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) return false;
  if (integer && !Number.isInteger(value)) return false;
  return true;
}

function gameStatsHasEpicId(value) {
  if (typeof value === "string") return EPIC_ACCOUNT_ID.test(value);
  if (Array.isArray(value)) return value.some(gameStatsHasEpicId);
  if (value && typeof value === "object") {
    return Object.keys(value).some((key) => {
      const folded = key.replace(/[_-]/g, "").toLowerCase();
      if (folded === "accountid" || folded === "epicid" || folded === "epicaccountid") return true;
      if (/^[0-9a-fA-F]{32}$/.test(key)) return true;
      return gameStatsHasEpicId(value[key]);
    });
  }
  return false;
}

function validOverallMetrics(block) {
  if (!block || typeof block !== "object" || Array.isArray(block)) return false;
  return gameStatsNumber(block.matches, true)
    && gameStatsNumber(block.wins, true)
    && gameStatsNumber(block.win_rate, false)
    && gameStatsNumber(block.kills, true)
    && gameStatsNumber(block.kd, false)
    && gameStatsNumber(block.minutes_played, true)
    && block.wins <= block.matches
    && block.win_rate <= 100;
}

function validFortniteMetrics(metrics) {
  if (!metrics || typeof metrics !== "object" || Array.isArray(metrics)) return false;
  const battle = metrics.battle_pass;
  if (!battle || typeof battle !== "object" || Array.isArray(battle)) return false;
  if (!gameStatsNumber(battle.level, true) || !gameStatsNumber(battle.progress_percent, true)) return false;
  if (!gameStatsNumber(battle.next_level, true) || battle.next_level !== battle.level + 1) return false;
  if (battle.progress_percent > 100) return false;
  if (!validOverallMetrics(metrics.season_overall) || !validOverallMetrics(metrics.lifetime_overall)) return false;
  if (!Array.isArray(metrics.season_modes) || metrics.season_modes.length !== 4) return false;
  for (let index = 0; index < 4; index++) {
    const row = metrics.season_modes[index];
    const mode = GAME_MODE_ORDER[index];
    if (!row || typeof row !== "object" || Array.isArray(row)) return false;
    if (row.mode !== mode || row.label !== GAME_MODE_LABELS[mode]) return false;
    if (!gameStatsNumber(row.matches, true) || !gameStatsNumber(row.wins, true) || !gameStatsNumber(row.kd, false)) {
      return false;
    }
    if (row.wins > row.matches) return false;
  }
  return true;
}

function wowArmoryURL(value) {
  const url = httpsURL(value);
  if (!url) return null;
  if (url.hostname !== "worldofwarcraft.blizzard.com") return null;
  if (url.search || url.hash) return null;
  const path = url.pathname.replace(/\/$/, "");
  if (path !== "/en-us/forever/us/armory/character/egil-strongbow") return null;
  return url.href.replace(/\/$/, "");
}

function wowHasOmittedField(value) {
  if (Array.isArray(value)) return value.some(wowHasOmittedField);
  if (value && typeof value === "object") {
    return Object.keys(value).some((key) => {
      const folded = key.replace(/-/g, "_").toLowerCase();
      if (WOW_OMITTED_KEYS[folded]) return true;
      return wowHasOmittedField(value[key]);
    });
  }
  return false;
}

function validWowProfession(row) {
  if (!row || typeof row !== "object" || Array.isArray(row)) return false;
  if (!gameStatsText(row.name) || !gameStatsNumber(row.skill, true) || !gameStatsNumber(row.max_skill, true)) {
    return false;
  }
  return row.max_skill >= 1 && row.skill <= row.max_skill;
}

function validWowProfessionList(rows) {
  if (!Array.isArray(rows) || rows.length === 0) return false;
  const seen = {};
  for (let index = 0; index < rows.length; index++) {
    const row = rows[index];
    if (!validWowProfession(row) || seen[row.name]) return false;
    seen[row.name] = true;
  }
  return true;
}

function validWowMetrics(metrics) {
  if (!metrics || typeof metrics !== "object" || Array.isArray(metrics)) return false;
  if (wowHasOmittedField(metrics)) return false;
  const character = metrics.character;
  const spec = metrics.active_spec;
  const pet = metrics.active_pet;
  const combat = metrics.combat;
  if (!character || typeof character !== "object" || Array.isArray(character)) return false;
  if (!spec || typeof spec !== "object" || Array.isArray(spec)) return false;
  if (!pet || typeof pet !== "object" || Array.isArray(pet)) return false;
  if (!combat || typeof combat !== "object" || Array.isArray(combat)) return false;
  if (!gameStatsText(character.name) || !gameStatsText(character.region) || !gameStatsText(character.ruleset)) {
    return false;
  }
  if (!gameStatsText(character.faction) || !gameStatsText(character.race) || !gameStatsText(character.class)) {
    return false;
  }
  if (!gameStatsNumber(character.level, true) || character.level < 1) return false;
  if (!gameStatsText(spec.name) || !gameStatsNumber(spec.points_spent, true)) return false;
  if (!gameStatsText(pet.name) || !gameStatsText(pet.family) || !gameStatsNumber(pet.level, true) || pet.level < 1) {
    return false;
  }
  if (!validWowProfessionList(metrics.primary_professions) || !validWowProfessionList(metrics.secondary_professions)) {
    return false;
  }
  return gameStatsNumber(combat.health, true)
    && gameStatsNumber(combat.mana, true)
    && gameStatsNumber(combat.agility, true)
    && gameStatsNumber(combat.attack_power, true)
    && gameStatsNumber(combat.crit_percent, true)
    && combat.crit_percent <= 100;
}

function validGameStatsDocument(data) {
  if (!data || typeof data !== "object" || Array.isArray(data)) return false;
  if (data.schema_version !== 1 || !gameStatsText(data.generated_at_ct)) return false;
  if (!Array.isArray(data.games) || data.games.length !== 4) return false;
  if (gameStatsHasEpicId(data)) return false;
  for (let index = 0; index < 4; index++) {
    const game = data.games[index];
    const slug = GAME_STATS_ORDER[index];
    if (!game || typeof game !== "object" || Array.isArray(game)) return false;
    if (game.slug !== slug || game.title !== GAME_STATS_TITLES[slug]) return false;
    if (!gameStatsText(game.platform) || !gameStatsText(game.as_of_ct) || !gameStatsText(game.source)) return false;
    if (game.gap_note != null && !gameStatsText(game.gap_note)) return false;
    if (slug === "fortnite") {
      if (game.refresh_mode !== "api" || (game.status !== "active" && game.status !== "stale")) return false;
      if (!validFortniteMetrics(game.verified_metrics)) return false;
    } else if (slug === "wow-forever") {
      if (game.refresh_mode !== "api" || (game.status !== "active" && game.status !== "stale")) return false;
      if (game.gap_note != null) return false;
      if (wowArmoryURL(game.profile_url) !== WOW_PROFILE_URL) return false;
      if (!validWowMetrics(game.verified_metrics)) return false;
    } else if (slug === "enshrouded") {
      if (game.refresh_mode !== "none" || game.status !== "unavailable") return false;
      if (game.verified_metrics != null) return false;
      if (!gameStatsText(game.status_display) || !gameStatsText(game.gap_note)) return false;
    } else {
      const metrics = game.verified_metrics;
      if (game.refresh_mode !== "manual" || game.status !== "manual_snapshot") return false;
      if (!metrics || typeof metrics !== "object" || Array.isArray(metrics)) return false;
      if (!gameStatsText(metrics.achievements) || !gameStatsText(metrics.time_played)) return false;
    }
  }
  return true;
}

function formatGameCount(value) {
  return Math.round(value).toLocaleString("en-US");
}

function formatGameKd(value) {
  return value.toFixed(2);
}

function formatGamePlayed(minutes) {
  const hours = Math.floor(minutes / 60);
  const mins = minutes % 60;
  return hours.toLocaleString("en-US") + "h " + mins + "m played";
}

function formatMatchWord(matches) {
  return matches === 1 ? "1 match" : formatGameCount(matches) + " matches";
}

function gameAsOfLine(game) {
  if (game.slug === "fortnite" || game.slug === "wow-forever") {
    return "Snapshot as of " + game.as_of_ct + " (" + game.source + ").";
  }
  if (game.slug === "enshrouded") return game.source + " · " + game.as_of_ct + ".";
  const parts = game.source.split(" · ");
  if (parts.length === 2) return parts[0] + " · " + game.as_of_ct + " (" + parts[1] + ").";
  return game.source + " · " + game.as_of_ct + ".";
}

function appendGameField(list, label, value) {
  const term = document.createElement("dt");
  term.textContent = label;
  const detail = document.createElement("dd");
  if (typeof value === "string") {
    detail.textContent = value;
  } else {
    detail.append(value);
  }
  list.append(term, detail);
}

function fortniteOverallLine(block) {
  return formatGameCount(block.matches) + " matches · "
    + formatGameCount(block.wins) + " wins (" + block.win_rate.toFixed(1) + "% win rate) · "
    + formatGameCount(block.kills) + " kills · "
    + formatGameKd(block.kd) + " K/D · "
    + formatGamePlayed(block.minutes_played);
}

function fortniteModeList(modes) {
  const list = document.createElement("ul");
  list.className = "arena-game-modes";
  modes.forEach((row) => {
    const item = document.createElement("li");
    item.textContent = row.label + " " + formatMatchWord(row.matches)
      + " / " + formatGameCount(row.wins) + " wins / " + formatGameKd(row.kd) + " K/D";
    list.append(item);
  });
  return list;
}

function wowCharacterLine(character) {
  return character.name + " (" + character.region + " · " + character.ruleset
    + " · Level " + character.level + " " + character.faction + " "
    + character.race + " " + character.class + ")";
}

function wowProfessionList(rows) {
  const list = document.createElement("ul");
  list.className = "arena-game-modes";
  rows.forEach((row) => {
    const item = document.createElement("li");
    item.textContent = row.name + " " + row.skill + " / " + row.max_skill;
    list.append(item);
  });
  return list;
}

function wowCombatLine(combat) {
  return "Health " + formatGameCount(combat.health)
    + " · Mana " + formatGameCount(combat.mana)
    + " · Agility " + formatGameCount(combat.agility)
    + " · Attack Power " + formatGameCount(combat.attack_power)
    + " · Crit " + combat.crit_percent + "%";
}

function wowArmoryLink(profileUrl) {
  const href = wowArmoryURL(profileUrl);
  if (href !== WOW_PROFILE_URL) return null;
  const wrap = document.createElement("p");
  wrap.className = "arena-game-link";
  const link = document.createElement("a");
  link.href = href;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.append(document.createTextNode("View Armory profile"));
  const opened = document.createElement("span");
  opened.className = "sr-only";
  opened.textContent = " (opens in a new tab)";
  link.append(opened);
  wrap.append(link);
  return wrap;
}

function fillGameCard(article, game) {
  const headingId = GAME_STATS_HEADINGS[game.slug];
  article.className = "card hairline arena-game";
  article.setAttribute("aria-labelledby", headingId);
  const asOf = document.createElement("p");
  asOf.className = "arena-game-asof";
  asOf.textContent = gameAsOfLine(game);
  const heading = document.createElement("h3");
  heading.id = headingId;
  heading.textContent = game.title;
  const fields = document.createElement("dl");
  fields.className = "arena-game-fields";
  if (game.slug === "fortnite") {
    const metrics = game.verified_metrics;
    const battle = metrics.battle_pass;
    appendGameField(
      fields,
      "Battle Pass",
      "Level " + battle.level + " (" + battle.progress_percent + "% to " + battle.next_level + ")"
    );
    appendGameField(fields, "Current Season (Overall)", fortniteOverallLine(metrics.season_overall));
    appendGameField(fields, "Current Season by Mode", fortniteModeList(metrics.season_modes));
    appendGameField(fields, "Lifetime (API Overall)", fortniteOverallLine(metrics.lifetime_overall));
  } else if (game.slug === "wow-forever") {
    const metrics = game.verified_metrics;
    appendGameField(fields, "Character", wowCharacterLine(metrics.character));
    appendGameField(
      fields,
      "Active Spec",
      metrics.active_spec.name + " (" + metrics.active_spec.points_spent + " points spent)"
    );
    appendGameField(
      fields,
      "Active Pet",
      metrics.active_pet.name + " (Level " + metrics.active_pet.level + " " + metrics.active_pet.family + ")"
    );
    appendGameField(fields, "Primary Professions", wowProfessionList(metrics.primary_professions));
    appendGameField(fields, "Secondary Professions", wowProfessionList(metrics.secondary_professions));
    appendGameField(fields, "Combat Snapshot", wowCombatLine(metrics.combat));
  } else if (game.slug === "enshrouded") {
    appendGameField(fields, "Status", game.status_display);
  } else {
    appendGameField(fields, "Achievements", game.verified_metrics.achievements);
    appendGameField(fields, "Time Played", game.verified_metrics.time_played);
  }
  const nodes = [asOf, heading, fields];
  if (game.slug === "wow-forever") {
    const armory = wowArmoryLink(game.profile_url);
    if (armory) nodes.push(armory);
  }
  if (typeof game.gap_note === "string" && game.gap_note) {
    const gap = document.createElement("p");
    gap.className = "arena-game-gap";
    gap.textContent = game.gap_note;
    nodes.push(gap);
  }
  article.replaceChildren(...nodes);
}

async function loadCurrentGames() {
  const section = document.getElementById("current-games");
  if (!section) return;
  const cards = GAME_STATS_ORDER.map((slug) => document.getElementById(GAME_STATS_HEADINGS[slug]));
  if (cards.some((heading) => !heading || !heading.closest("article.arena-game"))) return;
  try {
    const res = await fetch("../data/game-stats.json", { cache: "no-store" });
    if (!res.ok) throw new Error("no stats");
    const data = await res.json();
    if (!validGameStatsDocument(data)) throw new Error("invalid stats");
    data.games.forEach((game) => {
      const heading = document.getElementById(GAME_STATS_HEADINGS[game.slug]);
      const article = heading && heading.closest("article.arena-game");
      if (article) fillGameCard(article, game);
    });
  } catch {
    // Static Current Games cards stay.
  }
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
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !toggle || !header.classList.contains("is-open")) return;
    header.classList.remove("is-open");
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-label", "Open menu");
    document.body.style.overflow = "";
    toggle.focus();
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
setupHomepageSchedule();
loadVideos();
loadFeaturedRumble();
loadFeaturedRow();
loadArenaCatalog();
loadCurrentGames();
loadTwitch();
setupTikTok();
