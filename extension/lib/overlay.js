/**
 * Translated subtitles on YouTube's player: when to ask for them and what to show.
 *
 * The content script is the glue with the page and with chrome.*; the decisions are here.
 * createFollower() decides what to ask and when: on a watch page after the page loads and
 * after each of YouTube's own navigations, when the panel says a job was added, and every
 * POLL_MS while the last answer said pending. It does not poll otherwise. overlayText()
 * decides what the overlay shows at a moment of the video.
 */

import { normalizeChoices } from "./choices.js";
import { cueAt, normalizeCues } from "./cues.js";
import { videoIdFromUrl } from "./video.js";

export const POLL_MS = 2000;
// Failed asks in a row after which a pending translation is no longer asked for.
export const MAX_FAILURES = 15;

/** The video id of a watch page (/watch?v= or /live/ID), or null for any other page. */
export function watchVideoId(url) {
  const videoId = videoIdFromUrl(url);
  if (!videoId) {
    return null;
  }
  const path = new URL(url).pathname;
  return path === "/watch" || path.startsWith("/live/") ? videoId : null;
}

/**
 * Whether `url` is a page where the content script shows lines on the player: a watch or live
 * page on www.youtube.com, the only host the manifest runs it on.
 */
export function onPlayerPage(url) {
  return watchVideoId(url) !== null && new URL(url).hostname === "www.youtube.com";
}

/**
 * The text the overlay shows, or null to hide it.
 *
 * pageVideoId is the watch page's video (null off a watch page), cuesVideoId the video the
 * cues belong to, enabled the checkbox, adShowing whether an ad plays, and time the video's
 * current time in seconds.
 */
export function overlayText({ pageVideoId, cuesVideoId, enabled, adShowing, cues, time }) {
  if (!pageVideoId || pageVideoId !== cuesVideoId || !enabled || adShowing) {
    return null;
  }
  return cueAt(cues, time);
}

/**
 * What a change of the stored choices means for the content script: whether the overlay is
 * on, and whether the port changed, so the subtitles are asked for again.
 */
export function choicesChanged(oldValue, newValue) {
  const before = normalizeChoices(oldValue, []);
  const after = normalizeChoices(newValue, []);
  return { overlay: after.overlay, portChanged: before.port !== after.port };
}

// The answer of a reply, {} for none (an older server), or null when it is another video's.
function answerOf(reply, videoId) {
  const answer = reply?.subtitles;
  if (!answer || typeof answer !== "object") {
    return {};
  }
  if (typeof answer.video_id === "string" && answer.video_id !== videoId) {
    return null;
  }
  return answer;
}

/**
 * Follows the subtitles of the video on the page.
 *
 * ask(videoId) gives the service worker's reply ({ ok: true, subtitles } or { ok: false });
 * recall(videoId) the kept cues or null; remember(videoId, { language, cues }) keeps a whole
 * translation; render() is called whenever the cues change. The cues shown are the server's
 * lines when its last answer had some, else the kept ones.
 */
export function createFollower({
  ask,
  recall,
  remember,
  render,
  setTimer = setTimeout,
  clearTimer = clearTimeout,
}) {
  let videoId = null;
  let kept = [];
  let lines = [];
  let pending = false;
  let failures = 0;
  let asking = false;
  let askAgain = false;
  let timer = null;
  let generation = 0;
  let stopped = false;
  // The whole translation of this video kept last, so the same one is not written again.
  let keptKey = null;

  function cues() {
    return lines.length > 0 ? lines : kept;
  }

  function show() {
    try {
      render();
    } catch {
      // The page is the content script's business; a failed render changes nothing here.
    }
  }

  function unschedule() {
    if (timer !== null) {
      clearTimer(timer);
      timer = null;
    }
  }

  function schedule() {
    unschedule();
    if (pending && !stopped && videoId) {
      timer = setTimer(() => {
        timer = null;
        refresh();
      }, POLL_MS);
    }
  }

  function settle(id, reply) {
    if (!reply?.ok) {
      failures += 1;
      if (failures >= MAX_FAILURES) {
        pending = false;
      }
      return;
    }
    failures = 0;
    const answer = answerOf(reply, id);
    if (answer === null) {
      return;
    }
    const answered = normalizeCues(answer.cues);
    pending = answer.pending === true;
    const before = cues();
    lines = answered;
    if (cues() !== before) {
      show();
    }
    if (answered.length > 0 && answer.complete === true) {
      keep(id, answer, answered);
    }
  }

  // Keeps a whole translation once: the server answers the same one at every poll while
  // another job of the video is pending, and each write reaches every YouTube tab.
  function keep(id, answer, answered) {
    const language = answer.language ?? null;
    const key = JSON.stringify([answer.job_id ?? null, language, answered.length]);
    if (key === keptKey) {
      return;
    }
    keptKey = key;
    Promise.resolve()
      .then(() => remember(id, { language, cues: answered }))
      .catch(() => {
        if (keptKey === key) {
          keptKey = null;
        }
      });
  }

  async function refresh() {
    if (stopped || !videoId) {
      return;
    }
    if (asking) {
      askAgain = true;
      return;
    }
    asking = true;
    unschedule();
    const asked = generation;
    const id = videoId;
    let reply;
    try {
      reply = await ask(id);
    } catch {
      reply = { ok: false };
    }
    asking = false;
    if (!stopped && asked === generation) {
      settle(id, reply);
    }
    if (askAgain) {
      askAgain = false;
      refresh();
    } else if (asked === generation) {
      schedule();
    }
  }

  async function loadKept(id, asked) {
    let recalled = null;
    try {
      recalled = await recall(id);
    } catch {
      recalled = null;
    }
    if (stopped || asked !== generation || !Array.isArray(recalled)) {
      return;
    }
    const before = cues();
    kept = normalizeCues(recalled);
    if (cues() !== before) {
      show();
    }
  }

  function follow(next) {
    if (stopped) {
      return;
    }
    const id = next || null;
    if (id === videoId) {
      refresh();
      return;
    }
    generation += 1;
    unschedule();
    videoId = id;
    kept = [];
    lines = [];
    pending = false;
    failures = 0;
    keptKey = null;
    show();
    if (id) {
      loadKept(id, generation);
      refresh();
    }
  }

  return {
    /** Follows the video `videoId` (null off a watch page); the same video is asked again. */
    follow,
    /** Asks again for the video followed now. */
    refresh,
    /** Ends every timer; nothing is asked any more. */
    stop() {
      stopped = true;
      unschedule();
    },
    get videoId() {
      return videoId;
    },
    get cues() {
      return cues();
    },
  };
}
