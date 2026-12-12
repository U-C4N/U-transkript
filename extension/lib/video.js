/**
 * The YouTube video id in a tab's URL.
 *
 * Understands watch pages (also on m. and music.), shorts, live and embed pages,
 * youtube-nocookie.com embeds and youtu.be links, with any other query parameters.
 */

const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;
const YOUTUBE_HOSTS = new Set([
  "youtube.com",
  "www.youtube.com",
  "m.youtube.com",
  "music.youtube.com",
  "youtube-nocookie.com",
  "www.youtube-nocookie.com",
]);
const SHORT_HOSTS = new Set(["youtu.be", "www.youtu.be"]);
const PATH_KINDS = new Set(["shorts", "live", "embed"]);

function checked(candidate) {
  return typeof candidate === "string" && VIDEO_ID.test(candidate) ? candidate : null;
}

/** The 11-character video id of a YouTube video URL, or null for any other page. */
export function videoIdFromUrl(url) {
  if (typeof url !== "string" || url === "") {
    return null;
  }
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    return null;
  }
  const host = parsed.hostname.toLowerCase();
  const parts = parsed.pathname.split("/").filter(Boolean);
  if (SHORT_HOSTS.has(host)) {
    return checked(parts[0]);
  }
  if (!YOUTUBE_HOSTS.has(host)) {
    return null;
  }
  if (parts.length === 1 && parts[0] === "watch") {
    return checked(parsed.searchParams.get("v"));
  }
  if (parts.length >= 2 && PATH_KINDS.has(parts[0])) {
    return checked(parts[1]);
  }
  return null;
}
