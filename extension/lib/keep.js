/**
 * The whole translations kept in chrome.storage.local, for the videos shown last, so a
 * video's translation shows again while utmax-mcp is not running.
 *
 * The list is newest first: [{ videoId, language, cues }]. These functions decide what is
 * kept; the content script reads and writes the list.
 */

import { normalizeCues } from "./cues.js";

export const KEPT_KEY = "subtitles";
export const KEEP_VIDEOS = 10;

const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;

/** The stored list with every entry that is not a kept translation left out. */
export function normalizeKept(stored) {
  if (!Array.isArray(stored)) {
    return [];
  }
  const kept = [];
  const seen = new Set();
  for (const entry of stored) {
    if (!entry || typeof entry !== "object") {
      continue;
    }
    const { videoId, language } = entry;
    if (typeof videoId !== "string" || !VIDEO_ID.test(videoId) || seen.has(videoId)) {
      continue;
    }
    const cues = normalizeCues(entry.cues);
    if (cues.length === 0) {
      continue;
    }
    seen.add(videoId);
    kept.push({ videoId, language: typeof language === "string" ? language : null, cues });
    if (kept.length === KEEP_VIDEOS) {
      break;
    }
  }
  return kept;
}

/** The list with `videoId`'s translation first, replacing what was kept for it. */
export function keepTranslation(kept, videoId, { language = null, cues } = {}) {
  if (!Array.isArray(cues) || cues.length === 0) {
    return kept;
  }
  const others = kept.filter((entry) => entry.videoId !== videoId);
  return [{ videoId, language, cues }, ...others].slice(0, KEEP_VIDEOS);
}

/** The kept cues of `videoId` (or null), and the list with that video moved to the front. */
export function recallKept(kept, videoId) {
  const entry = kept.find((item) => item.videoId === videoId);
  if (!entry) {
    return { cues: null, kept };
  }
  return {
    cues: entry.cues,
    kept: [entry, ...kept.filter((item) => item !== entry)],
  };
}
