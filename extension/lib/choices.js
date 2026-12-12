/** The panel's remembered choices (chrome.storage.local), checked against what is allowed. */

export const DEFAULTS = { format: "mp4", subtitles: "original", language: "en", port: 47813 };

const FORMATS = ["mp4", "mp3"];
const SUBTITLES = ["none", "original", "translated"];

function port(value) {
  if (typeof value !== "number" && typeof value !== "string") {
    return DEFAULTS.port;
  }
  const number = typeof value === "string" && value.trim() !== "" ? Number(value) : value;
  return Number.isInteger(number) && number >= 1 && number <= 65535 ? number : DEFAULTS.port;
}

/** The stored choices with every unknown or missing value replaced by its default. */
export function normalizeChoices(stored, languages) {
  const saved = stored && typeof stored === "object" ? stored : {};
  const codes = new Set((languages ?? []).map((language) => language.code));
  return {
    format: FORMATS.includes(saved.format) ? saved.format : DEFAULTS.format,
    subtitles: SUBTITLES.includes(saved.subtitles) ? saved.subtitles : DEFAULTS.subtitles,
    language: codes.has(saved.language) ? saved.language : DEFAULTS.language,
    port: port(saved.port),
  };
}
