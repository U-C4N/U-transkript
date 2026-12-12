/** The lines of a translation, and the one to show at a moment of the video. */

function isCue(cue) {
  if (!cue || typeof cue !== "object") {
    return false;
  }
  const { start, end, text } = cue;
  return (
    typeof start === "number" &&
    typeof end === "number" &&
    Number.isFinite(start) &&
    Number.isFinite(end) &&
    start >= 0 &&
    end > start &&
    typeof text === "string" &&
    text.trim() !== ""
  );
}

/**
 * The well-formed cues of `raw` as { start, end, text }, in seconds, sorted by start.
 *
 * Anything that is not a cue with a time span and a text is left out.
 */
export function normalizeCues(raw) {
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw
    .filter(isCue)
    .map(({ start, end, text }) => ({ start, end, text }))
    .sort((a, b) => a.start - b.start || a.end - b.end);
}

/**
 * The text of the cue to show at `seconds`, or null.
 *
 * A cue covers its start up to, but not including, its end. Of the cues that cover the
 * moment, the one that started last wins. `cues` is what normalizeCues() returned.
 */
export function cueAt(cues, seconds) {
  if (!Array.isArray(cues) || cues.length === 0 || typeof seconds !== "number") {
    return null;
  }
  if (!Number.isFinite(seconds)) {
    return null;
  }
  // The last cue that started at or before the moment.
  let low = 0;
  let high = cues.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (cues[middle].start <= seconds) {
      low = middle + 1;
    } else {
      high = middle;
    }
  }
  for (let index = low - 1; index >= 0; index -= 1) {
    if (cues[index].end > seconds) {
      return cues[index].text;
    }
  }
  return null;
}

/**
 * The first moment after `seconds` at which a cue starts or ends, or null when none does.
 *
 * Until then cueAt() gives the same text, so the overlay need not look before it.
 */
export function nextChange(cues, seconds) {
  if (!Array.isArray(cues) || typeof seconds !== "number" || !Number.isFinite(seconds)) {
    return null;
  }
  let next = null;
  for (const cue of cues) {
    if (cue.start > seconds) {
      // The cues are sorted by start, and every later one starts and ends after this start.
      return next === null ? cue.start : Math.min(next, cue.start);
    }
    if (cue.end > seconds && (next === null || cue.end < next)) {
      next = cue.end;
    }
  }
  return next;
}
