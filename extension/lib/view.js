/**
 * What the panel shows, decided from the bridge's status, the tab's video and the choices.
 *
 * The panel renders viewModel() and nothing else decides what shows.
 */

import { PROTOCOL } from "./bridge.js";

/** Every string of the panel. */
export const COPY = {
  connected: "connected",
  notConnected: "not connected",
  notRunning:
    "utmax-mcp is not running. Start your AI assistant (Claude Code, Codex or Claude Desktop) with the utmax MCP server.",
  updateExtension: "This utmax-mcp is newer than the extension. Update the extension.",
  updateServer: "This utmax-mcp is older than the extension. Update utmax-mcp.",
  openVideo: "Open a YouTube video.",
  translationServer: (model) => "Translation: server model " + model,
  translationListening: "Translation: assistant is listening",
  translationNotListening:
    'Translation: assistant is not listening. Say "serve the utmax extension" to it.',
  states: {
    queued: "Queued",
    waiting_for_assistant: "Waiting for the assistant",
    translating: "Translating",
    downloading: "Downloading",
    done: "Done",
    failed: "Failed",
    cancelled: "Cancelled",
  },
  already: "Already downloaded",
  again: "Download again",
  format: "Format",
  mp4: "MP4",
  mp3: "MP3",
  subtitles: "Subtitles",
  none: "None",
  original: "The video's own",
  translateTo: "Translate to",
  download: "Download",
  subtitlesOnly: "Subtitles only",
  cancel: "Cancel",
  copy: "Copy",
  copied: "Copied",
  settings: "Settings",
  port: "Port",
  showOnVideo: "Show on video",
  overlay: "Show translated subtitles on the video",
  showing: "Showing on the video",
  reloadTab: "Reload this YouTube tab to show the subtitles on it.",
  olderServer:
    "This utmax-mcp is older than the extension. Restart your AI assistant so it starts the new one.",
  saved: "Saved translations",
};

const RUNNING = new Set(["queued", "waiting_for_assistant", "translating", "downloading"]);
const ENDED = new Set(["done", "failed", "cancelled"]);

function sentence(error) {
  if (!error) {
    return null;
  }
  if (typeof error === "string") {
    return error;
  }
  return [error.message, error.suggestion].filter(Boolean).join(" ") || null;
}

function jobLabel(job, skipped, showing) {
  if (skipped) {
    return COPY.already;
  }
  if (showing) {
    return COPY.showing;
  }
  return COPY.states[job.state] ?? job.state;
}

function jobView(job) {
  const done = job.state === "done";
  const skipped = done && job.skipped === true;
  // A player job writes no file: it is done when its translation shows on the video.
  const player = job.output === "player";
  const showing = done && player;
  const label = jobLabel(job, skipped, showing);
  const message = job.message ?? null;
  return {
    id: job.id,
    title: job.title || job.video_id,
    label,
    percent: typeof job.progress === "number" ? Math.round(job.progress * 100) : null,
    // The server's "showing on the video" would repeat the label.
    message: showing && message?.toLowerCase() === label.toLowerCase() ? null : message,
    canCancel: RUNNING.has(job.state),
    path: done && !player ? (job.path ?? null) : null,
    error: job.state === "failed" ? sentence(job.error) : null,
    canRetry: skipped,
  };
}

function jobViews(jobs, videoId) {
  const newest = videoId ? jobs.find((job) => job.video_id === videoId) : undefined;
  const shown = jobs.filter((job) => job === newest || RUNNING.has(job.state));
  if (newest) {
    shown.splice(shown.indexOf(newest), 1);
    shown.unshift(newest);
  }
  return shown.map(jobView);
}

/**
 * Follows the jobs of the tab's video, so the panel knows when to ask for its saved
 * translations again. `watched` holds the IDs of the video's jobs that ran at the last poll
 * and of the jobs the panel posted since. Gives `running`, the IDs of the video's jobs that run
 * now (the next `watched`), and `ended`: whether a watched job ended or left the board.
 */
export function followJobs(watched, jobs, videoId) {
  const running = new Set(
    (Array.isArray(jobs) ? jobs : [])
      .filter((job) => job?.video_id === videoId && !ENDED.has(job.state))
      .map((job) => job.id),
  );
  const ended = [...watched].some((id) => !running.has(id));
  return { running, ended };
}

/**
 * `watched` with the job the panel posted, the answer of POST /v1/jobs, when it is a job of
 * the tab's video. A job that shows a saved translation ends within milliseconds, before any
 * poll sees it run, so it is watched from the moment it is posted.
 */
export function watchPosted(watched, job, videoId) {
  const next = new Set(watched);
  if (job?.video_id === videoId && typeof job.id === "string") {
    next.add(job.id);
  }
  return next;
}

function translationLine(translation) {
  if (translation?.mode === "server") {
    return COPY.translationServer(translation.model);
  }
  return translation?.assistant_listening ? COPY.translationListening : COPY.translationNotListening;
}

/** The name a language shows under: "Turkish (Türkçe)", or "English" when both are the same. */
export function languageLabel(language) {
  return language.native && language.native !== language.name
    ? `${language.name} (${language.native})`
    : language.name;
}

/**
 * The saved translations of the tab's video, from the answer of
 * GET /v1/videos/{id}/translations, in its order (the one used last first).
 */
function savedViews(saved, videoId, languages) {
  if (!videoId || saved?.video_id !== videoId || !Array.isArray(saved.translations)) {
    return [];
  }
  const known = Array.isArray(languages) ? languages : [];
  return saved.translations
    .filter((entry) => typeof entry?.language === "string" && entry.language !== "")
    .map((entry) => {
      const language = known.find((item) => item?.code === entry.language);
      return {
        language: entry.language,
        label: language?.name ? languageLabel(language) : entry.language,
        showing: entry.language === saved.showing,
        path: typeof entry.path === "string" ? entry.path : null,
      };
    });
}

function disconnected(notice, subtitles) {
  return {
    bulb: "off",
    bulbLabel: COPY.notConnected,
    title: null,
    notice,
    canChoose: false,
    canOriginal: false,
    canDownload: false,
    canSubtitlesOnly: false,
    canShowOnVideo: false,
    canShowSaved: false,
    subtitles,
    translation: null,
    jobs: [],
    saved: [],
  };
}

/**
 * The sentence the panel shows for a failed action, or null.
 *
 * `request` is the body of the job that was posted, if any. A utmax-mcp started before the
 * extension learned "Show on video" refuses its output; that is said plainly, since its own
 * message would only list the outputs it knows.
 */
export function actionErrorText(error, request) {
  if (!error) {
    return null;
  }
  if (
    error.status === 400 &&
    request?.output === "player" &&
    typeof error.message === "string" &&
    error.message.startsWith("output must be")
  ) {
    return COPY.olderServer;
  }
  return sentence(error) || String(error);
}

/**
 * The panel's state.
 *
 * link is what bridge.status() returned; video the GET /v1/videos answer (null while it
 * loads); videoError the BridgeError of that request; choices the normalized choices.
 * playerPage says whether the tab is a page where the subtitles show on the player (see
 * onPlayerPage() in overlay.js), and reloadTab that the tab's content script did not answer.
 * saved is the GET /v1/videos/{id}/translations answer (null before it came, or from an older
 * utmax-mcp) and languages the language list, which names the saved translations.
 */
export function viewModel({
  link,
  videoId,
  video,
  videoError,
  choices,
  playerPage,
  reloadTab,
  saved = null,
  languages = [],
}) {
  const choice = choices.subtitles;
  const status = link?.connected ? link.status : null;
  if (!status) {
    return disconnected(COPY.notRunning, choice);
  }
  if (status.protocol !== PROTOCOL) {
    const newer = typeof status.protocol === "number" && status.protocol > PROTOCOL;
    return disconnected(newer ? COPY.updateExtension : COPY.updateServer, choice);
  }
  const loaded = Boolean(video) && !videoError;
  const tracks = loaded && Array.isArray(video.tracks) ? video.tracks : [];
  const canChoose = Boolean(videoId) && !videoError;
  const canOriginal = canChoose && tracks.length > 0;
  const subtitles = loaded && !canOriginal && choice !== "none" ? "none" : choice;
  let notice = null;
  if (!videoId) {
    notice = COPY.openVideo;
  } else if (videoError) {
    notice = sentence(videoError);
  } else if (reloadTab === true) {
    notice = COPY.reloadTab;
  }
  return {
    bulb: "on",
    bulbLabel: COPY.connected,
    title: (videoId && loaded && video.video?.title) || null,
    notice,
    canChoose,
    canOriginal,
    canDownload: canChoose && (loaded || subtitles === "none"),
    canSubtitlesOnly: canOriginal && subtitles !== "none",
    canShowOnVideo: canOriginal && subtitles === "translated" && playerPage === true,
    // A saved translation needs neither the video's tracks nor the choices.
    canShowSaved: Boolean(videoId) && playerPage === true,
    subtitles,
    translation: translationLine(status.translation),
    jobs: jobViews(Array.isArray(status.jobs) ? status.jobs : [], videoId),
    saved: savedViews(saved, videoId, languages),
  };
}
