/**
 * The messages between the content script on YouTube, the service worker and the panel.
 *
 * The content script never talks to the bridge, which refuses web origins: it sends
 * { type: SUBTITLES, videoId } to the service worker, which asks the bridge and answers
 * { ok: true, subtitles } or { ok: false }. The panel sends { type: REFRESH } to the tab
 * after it posted a job, so the content script asks at once.
 */

export const SUBTITLES = "utmax:subtitles";
export const REFRESH = "utmax:refresh";

const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;

function fromSelf(sender, extensionId) {
  return Boolean(extensionId) && sender?.id === extensionId;
}

/** Whether `message` is this extension's request for a video's subtitles. */
export function isSubtitlesRequest(message, sender, extensionId) {
  return (
    fromSelf(sender, extensionId) &&
    message?.type === SUBTITLES &&
    typeof message.videoId === "string"
  );
}

/** Whether `message` is this extension's request to ask for the subtitles again. */
export function isRefresh(message, sender, extensionId) {
  return fromSelf(sender, extensionId) && message?.type === REFRESH;
}

/**
 * The service worker's answer to a request for `videoId`'s subtitles.
 *
 * subtitles is the bridge's answer, or null when the server has no such route (an older
 * utmax-mcp). Anything that fails is { ok: false }.
 */
export async function subtitlesReply(bridge, videoId) {
  if (typeof videoId !== "string" || !VIDEO_ID.test(videoId)) {
    return { ok: false };
  }
  try {
    return { ok: true, subtitles: await bridge.subtitles(videoId) };
  } catch {
    return { ok: false };
  }
}
