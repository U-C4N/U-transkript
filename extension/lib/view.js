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
};

const RUNNING = new Set(["queued", "waiting_for_assistant", "translating", "downloading"]);

function sentence(error) {
  if (!error) {
    return null;
  }
  if (typeof error === "string") {
    return error;
  }
  return [error.message, error.suggestion].filter(Boolean).join(" ") || null;
}

function jobView(job) {
  const done = job.state === "done";
  const skipped = done && job.skipped === true;
  return {
    id: job.id,
    title: job.title || job.video_id,
    label: skipped ? COPY.already : (COPY.states[job.state] ?? job.state),
    percent: typeof job.progress === "number" ? Math.round(job.progress * 100) : null,
    message: job.message ?? null,
    canCancel: RUNNING.has(job.state),
    path: done ? (job.path ?? null) : null,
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

function translationLine(translation) {
  if (translation?.mode === "server") {
    return COPY.translationServer(translation.model);
  }
  return translation?.assistant_listening ? COPY.translationListening : COPY.translationNotListening;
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
    subtitles,
    translation: null,
    jobs: [],
  };
}

/**
 * The panel's state.
 *
 * link is what bridge.status() returned; video the GET /v1/videos answer (null while it
 * loads); videoError the BridgeError of that request; choices the normalized choices.
 */
export function viewModel({ link, videoId, video, videoError, choices }) {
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
    subtitles,
    translation: translationLine(status.translation),
    jobs: jobViews(Array.isArray(status.jobs) ? status.jobs : [], videoId),
  };
}
