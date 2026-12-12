import assert from "node:assert/strict";
import { test } from "node:test";

import { DEFAULTS } from "../lib/choices.js";
import { BridgeError } from "../lib/bridge.js";
import { actionErrorText, COPY, followJobs, viewModel, watchPosted } from "../lib/view.js";

const ID = "dQw4w9WgXcQ";
const OTHER = "jNQXAC9IVRw";
const OFFLINE = { connected: false, status: null };
const TRACK = { language_code: "en", language: "English", is_generated: false };
const VIDEO = {
  video: { video_id: ID, title: "Never Gonna Give You Up", channel: "Rick", duration_seconds: 213 },
  tracks: [TRACK],
};
const SILENT = { ...VIDEO, tracks: [] };

function job(overrides) {
  return {
    id: "j1",
    video_id: ID,
    title: "Never Gonna Give You Up",
    output: "mp4",
    subtitles: "original",
    language: null,
    state: "queued",
    progress: null,
    message: "queued",
    path: null,
    files: [],
    skipped: false,
    error: null,
    created_at: "2026-12-12T10:00:00Z",
    ...overrides,
  };
}

function link({ jobs = [], protocol = 1, translation } = {}) {
  return {
    connected: true,
    status: {
      name: "utmax",
      version: "0.3.0",
      protocol,
      download_dir: "C:/Downloads",
      translation: translation ?? { mode: "assistant", model: null, assistant_listening: false },
      jobs,
    },
  };
}

function view(overrides) {
  return viewModel({
    link: link(),
    videoId: ID,
    video: VIDEO,
    videoError: null,
    choices: DEFAULTS,
    playerPage: true,
    ...overrides,
  });
}

function assertControlsOff(model) {
  assert.equal(model.canChoose, false);
  assert.equal(model.canOriginal, false);
  assert.equal(model.canDownload, false);
  assert.equal(model.canSubtitlesOnly, false);
}

test("the copy of the panel", () => {
  assert.equal(COPY.connected, "connected");
  assert.equal(COPY.notConnected, "not connected");
  assert.equal(
    COPY.notRunning,
    "utmax-mcp is not running. Start your AI assistant (Claude Code, Codex or Claude Desktop) with the utmax MCP server.",
  );
  assert.equal(
    COPY.updateExtension,
    "This utmax-mcp is newer than the extension. Update the extension.",
  );
  assert.equal(COPY.updateServer, "This utmax-mcp is older than the extension. Update utmax-mcp.");
  assert.equal(COPY.openVideo, "Open a YouTube video.");
  assert.equal(COPY.translationServer("gemini=gemini-3.8-flash"), "Translation: server model gemini=gemini-3.8-flash");
  assert.equal(COPY.translationListening, "Translation: assistant is listening");
  assert.equal(
    COPY.translationNotListening,
    'Translation: assistant is not listening. Say "serve the utmax extension" to it.',
  );
  assert.deepEqual(COPY.states, {
    queued: "Queued",
    waiting_for_assistant: "Waiting for the assistant",
    translating: "Translating",
    downloading: "Downloading",
    done: "Done",
    failed: "Failed",
    cancelled: "Cancelled",
  });
  assert.equal(COPY.already, "Already downloaded");
  assert.equal(COPY.again, "Download again");
});

test("not connected: the bulb is off and nothing can be done", () => {
  const model = view({ link: OFFLINE, video: null });
  assert.equal(model.bulb, "off");
  assert.equal(model.bulbLabel, COPY.notConnected);
  assert.equal(model.notice, COPY.notRunning);
  assertControlsOff(model);
  assert.deepEqual(model.jobs, []);
  assert.equal(model.translation, null);
});

test("connected: the bulb is lit and the video can be downloaded", () => {
  const model = view();
  assert.equal(model.bulb, "on");
  assert.equal(model.bulbLabel, COPY.connected);
  assert.equal(model.notice, null);
  assert.equal(model.title, "Never Gonna Give You Up");
  assert.equal(model.canChoose, true);
  assert.equal(model.canOriginal, true);
  assert.equal(model.canDownload, true);
  assert.equal(model.canSubtitlesOnly, true);
  assert.equal(model.subtitles, "original");
});

test("a newer server asks to update the extension", () => {
  const model = view({ link: link({ protocol: 2, jobs: [job({ state: "downloading" })] }) });
  assert.equal(model.bulb, "off");
  assert.equal(model.bulbLabel, COPY.notConnected);
  assert.equal(model.notice, COPY.updateExtension);
  assertControlsOff(model);
  assert.deepEqual(model.jobs, []);
  assert.equal(model.translation, null);
});

test("an older server asks to update utmax-mcp", () => {
  for (const protocol of [0, null, "1"]) {
    const model = view({ link: link({ protocol }) });
    assert.equal(model.bulb, "off");
    assert.equal(model.notice, COPY.updateServer, String(protocol));
    assertControlsOff(model);
  }
});

test("without a video the controls are off but running jobs and the translation show", () => {
  const running = job({ id: "j2", video_id: OTHER, state: "downloading", progress: 0.5 });
  const finished = job({ id: "j3", video_id: OTHER, state: "done", path: "C:/a.mp4" });
  const model = view({ link: link({ jobs: [running, finished] }), videoId: null, video: null });
  assert.equal(model.bulb, "on");
  assert.equal(model.notice, COPY.openVideo);
  assert.equal(model.title, null);
  assertControlsOff(model);
  assert.deepEqual(
    model.jobs.map((item) => item.id),
    ["j2"],
  );
  assert.equal(model.translation, COPY.translationNotListening);
});

test("a video error is the notice and nothing can be downloaded", () => {
  const videoError = { message: "Video unavailable.", suggestion: "Check the link." };
  const model = view({ video: null, videoError });
  assert.equal(model.bulb, "on");
  assert.equal(model.notice, "Video unavailable. Check the link.");
  assertControlsOff(model);
  const bare = view({ video: null, videoError: { message: "Video unavailable.", suggestion: null } });
  assert.equal(bare.notice, "Video unavailable.");
});

test("a video without subtitles allows only none", () => {
  for (const subtitles of ["original", "translated"]) {
    const model = view({ video: SILENT, choices: { ...DEFAULTS, subtitles } });
    assert.equal(model.canOriginal, false);
    assert.equal(model.subtitles, "none");
    assert.equal(model.canDownload, true);
    assert.equal(model.canSubtitlesOnly, false);
  }
});

test("subtitles only needs a track and a choice other than none", () => {
  assert.equal(view({ choices: { ...DEFAULTS, subtitles: "none" } }).canSubtitlesOnly, false);
  assert.equal(view({ choices: { ...DEFAULTS, subtitles: "translated" } }).canSubtitlesOnly, true);
});

test("while the video loads only a download without subtitles is possible", () => {
  const loading = view({ video: null });
  assert.equal(loading.title, null);
  assert.equal(loading.canChoose, true);
  assert.equal(loading.canOriginal, false);
  assert.equal(loading.subtitles, "original");
  assert.equal(loading.canDownload, false);
  assert.equal(loading.canSubtitlesOnly, false);
  const none = view({ video: null, choices: { ...DEFAULTS, subtitles: "none" } });
  assert.equal(none.canDownload, true);
});

test("the translation line names the server model", () => {
  const translation = { mode: "server", model: "gemini=gemini-3.8-flash", assistant_listening: false };
  const model = view({ link: link({ translation }) });
  assert.equal(model.translation, "Translation: server model gemini=gemini-3.8-flash");
});

test("the translation line says whether the assistant listens", () => {
  const listening = { mode: "assistant", model: null, assistant_listening: true };
  assert.equal(view({ link: link({ translation: listening }) }).translation, COPY.translationListening);
  assert.equal(view().translation, COPY.translationNotListening);
});

test("the jobs are the newest of this video and every other running job", () => {
  const jobs = [
    job({ id: "a", video_id: OTHER, state: "waiting_for_assistant" }),
    job({ id: "b", video_id: ID, state: "done", path: "C:/new.mp4" }),
    job({ id: "c", video_id: OTHER, state: "done" }),
    job({ id: "d", video_id: ID, state: "translating", progress: 0.25 }),
    job({ id: "e", video_id: ID, state: "failed" }),
    job({ id: "f", video_id: OTHER, state: "queued" }),
    job({ id: "g", video_id: OTHER, state: "cancelled" }),
  ];
  const model = view({ link: link({ jobs }) });
  assert.deepEqual(
    model.jobs.map((item) => item.id),
    ["b", "a", "d", "f"],
  );
});

test("a running job shows its state, progress, message and can be cancelled", () => {
  const running = job({ state: "downloading", progress: 0.623, message: "downloading: 12.3 of 80.1 MB" });
  const [item] = view({ link: link({ jobs: [running] }) }).jobs;
  assert.deepEqual(item, {
    id: "j1",
    title: "Never Gonna Give You Up",
    label: "Downloading",
    percent: 62,
    message: "downloading: 12.3 of 80.1 MB",
    canCancel: true,
    path: null,
    error: null,
    canRetry: false,
  });
  for (const state of ["queued", "waiting_for_assistant", "translating", "downloading"]) {
    const [one] = view({ link: link({ jobs: [job({ state })] }) }).jobs;
    assert.equal(one.canCancel, true, state);
    assert.equal(one.label, COPY.states[state]);
    assert.equal(one.percent, null);
  }
});

test("a job without a title shows its video id", () => {
  const [item] = view({ link: link({ jobs: [job({ title: null })] }) }).jobs;
  assert.equal(item.title, ID);
});

test("a finished job shows its path", () => {
  const done = job({ state: "done", progress: 1, path: "C:/Downloads/a.mp4", message: "done" });
  const [item] = view({ link: link({ jobs: [done] }) }).jobs;
  assert.equal(item.label, "Done");
  assert.equal(item.percent, 100);
  assert.equal(item.path, "C:/Downloads/a.mp4");
  assert.equal(item.canCancel, false);
  assert.equal(item.canRetry, false);
  assert.equal(item.error, null);
});

test("a failed job shows its message and suggestion", () => {
  const error = { message: "No transcript.", suggestion: "Pick another video." };
  const [item] = view({ link: link({ jobs: [job({ state: "failed", error })] }) }).jobs;
  assert.equal(item.label, "Failed");
  assert.equal(item.error, "No transcript. Pick another video.");
  assert.equal(item.canCancel, false);
  assert.equal(item.path, null);
  const [bare] = view({
    link: link({ jobs: [job({ state: "failed", error: { message: "Boom.", suggestion: null } })] }),
  }).jobs;
  assert.equal(bare.error, "Boom.");
});

test("a cancelled job can do nothing more", () => {
  const [item] = view({ link: link({ jobs: [job({ state: "cancelled" })] }) }).jobs;
  assert.equal(item.label, "Cancelled");
  assert.equal(item.canCancel, false);
  assert.equal(item.canRetry, false);
});

test("a skipped job is already downloaded and can be downloaded again", () => {
  const skipped = job({ state: "done", skipped: true, path: "C:/Downloads/a.mp4" });
  const [item] = view({ link: link({ jobs: [skipped] }) }).jobs;
  assert.equal(item.label, "Already downloaded");
  assert.equal(item.canRetry, true);
  assert.equal(item.path, "C:/Downloads/a.mp4");
});

test("a lost connection clears the jobs", () => {
  const jobs = [job({ state: "downloading", progress: 0.5 })];
  assert.equal(view({ link: link({ jobs }) }).jobs.length, 1);
  const lost = view({ link: OFFLINE });
  assert.deepEqual(lost.jobs, []);
  assert.equal(lost.bulb, "off");
  assert.equal(lost.translation, null);
});

test("the copy of the player's subtitles", () => {
  assert.equal(COPY.showOnVideo, "Show on video");
  assert.equal(COPY.overlay, "Show translated subtitles on the video");
  assert.equal(COPY.showing, "Showing on the video");
});

test("show on video needs a video with subtitles and translate to", () => {
  const translated = { ...DEFAULTS, subtitles: "translated" };
  assert.equal(view({ choices: translated }).canShowOnVideo, true);
  assert.equal(view().canShowOnVideo, false);
  assert.equal(view({ choices: { ...DEFAULTS, subtitles: "none" } }).canShowOnVideo, false);
  assert.equal(view({ video: SILENT, choices: translated }).canShowOnVideo, false);
  assert.equal(view({ video: null, choices: translated }).canShowOnVideo, false);
  const videoError = { message: "Video unavailable.", suggestion: null };
  assert.equal(view({ video: null, videoError, choices: translated }).canShowOnVideo, false);
  assert.equal(view({ videoId: null, video: null, choices: translated }).canShowOnVideo, false);
  assert.equal(view({ link: OFFLINE, choices: translated }).canShowOnVideo, false);
  assert.equal(view({ link: link({ protocol: 2 }), choices: translated }).canShowOnVideo, false);
});

test("show on video is off where the overlay does not show, such as a Short", () => {
  const translated = { ...DEFAULTS, subtitles: "translated" };
  for (const playerPage of [false, undefined]) {
    const model = view({ choices: translated, playerPage });
    assert.equal(model.canShowOnVideo, false, String(playerPage));
    assert.equal(model.canSubtitlesOnly, true);
    assert.equal(model.canDownload, true);
  }
});

test("a tab the content script does not reach asks to be reloaded", () => {
  assert.equal(COPY.reloadTab, "Reload this YouTube tab to show the subtitles on it.");
  assert.equal(view().notice, null);
  assert.equal(view({ reloadTab: true }).notice, COPY.reloadTab);
  const videoError = { message: "Video unavailable.", suggestion: null };
  assert.equal(view({ reloadTab: true, video: null, videoError }).notice, "Video unavailable.");
  assert.equal(view({ reloadTab: true, link: OFFLINE }).notice, COPY.notRunning);
});

test("an older utmax-mcp that refuses a player job is named as such", () => {
  const player = { video: ID, output: "player", subtitles: "translated", language: "tr" };
  const refused = new BridgeError("output must be mp4, mp3 or subtitles, not 'player'.", {
    suggestion: 'Send "output" as "mp4", "mp3" or "subtitles".',
    status: 400,
  });
  assert.equal(
    COPY.olderServer,
    "This utmax-mcp is older than the extension. Restart your AI assistant so it starts the new one.",
  );
  assert.equal(actionErrorText(refused, player), COPY.olderServer);
  assert.equal(
    actionErrorText(refused, { ...player, output: "mp4" }),
    `output must be mp4, mp3 or subtitles, not 'player'. Send "output" as "mp4", "mp3" or "subtitles".`,
  );
  const other = new BridgeError("language is not supported.", { status: 400 });
  assert.equal(actionErrorText(other, player), "language is not supported.");
  assert.equal(actionErrorText(null, player), null);
  assert.equal(actionErrorText(new Error("Clipboard blocked"), null), "Clipboard blocked");
  assert.equal(actionErrorText("plain", null), "plain");
});

test("a player job that is done is showing on the video and has no path", () => {
  const player = job({
    output: "player",
    subtitles: "translated",
    language: "tr",
    state: "done",
    progress: 1,
    path: null,
    message: "showing on the video",
  });
  const [item] = view({ link: link({ jobs: [player] }) }).jobs;
  assert.equal(item.label, "Showing on the video");
  assert.equal(item.path, null);
  assert.equal(item.message, null);
  assert.equal(item.canRetry, false);
  assert.equal(item.canCancel, false);
  const reused = { ...player, message: "used the translation made earlier" };
  const [again] = view({ link: link({ jobs: [reused] }) }).jobs;
  assert.equal(again.label, "Showing on the video");
  assert.equal(again.message, "used the translation made earlier");
});

test("a player job that runs shows its state like any other", () => {
  const player = job({ output: "player", subtitles: "translated", language: "tr", state: "translating", progress: 0.5 });
  const [item] = view({ link: link({ jobs: [player] }) }).jobs;
  assert.equal(item.label, "Translating");
  assert.equal(item.percent, 50);
  assert.equal(item.canCancel, true);
});

const LANGUAGES = [
  { code: "en", name: "English", native: "English" },
  { code: "tr", name: "Turkish", native: "Türkçe" },
  { code: "de", name: "German", native: "Deutsch" },
];
const TR_PATH = "C:\\Users\\me\\Downloads\\utmax\\translations\\Title [dQw4w9WgXcQ].tr.srt";
const EN_PATH = "C:\\Users\\me\\Downloads\\utmax\\translations\\Title [dQw4w9WgXcQ].en.srt";

function saved(translations, showing = null, videoId = ID) {
  return { video_id: videoId, showing, translations };
}

test("the copy of the saved translations", () => {
  assert.equal(COPY.saved, "Saved translations");
});

test("without an answer or with an empty list nothing is saved", () => {
  assert.deepEqual(view({ languages: LANGUAGES }).saved, []);
  assert.deepEqual(view({ saved: null, languages: LANGUAGES }).saved, []);
  assert.deepEqual(view({ saved: saved([]), languages: LANGUAGES }).saved, []);
});

test("the saved translations in the route's order, with the one showing marked", () => {
  const answer = saved(
    [
      { language: "tr", path: TR_PATH },
      { language: "en", path: EN_PATH },
    ],
    "tr",
  );
  assert.deepEqual(view({ saved: answer, languages: LANGUAGES }).saved, [
    { language: "tr", label: "Turkish (Türkçe)", showing: true, path: TR_PATH },
    { language: "en", label: "English", showing: false, path: EN_PATH },
  ]);
  const none = view({ saved: { ...answer, showing: null }, languages: LANGUAGES }).saved;
  assert.deepEqual(
    none.map((item) => item.showing),
    [false, false],
  );
});

test("a saved language that is not in the list is labelled with its code", () => {
  const answer = saved([{ language: "x-klingon", path: "C:/t/a [dQw4w9WgXcQ].x-klingon.srt" }]);
  const [item] = view({ saved: answer, languages: LANGUAGES }).saved;
  assert.equal(item.label, "x-klingon");
  const [bare] = view({ saved: saved([{ language: "tr", path: TR_PATH }]) }).saved;
  assert.equal(bare.label, "tr");
});

test("the saved translations of another video or a broken answer are not listed", () => {
  const other = saved([{ language: "tr", path: TR_PATH }], "tr", OTHER);
  assert.deepEqual(view({ saved: other, languages: LANGUAGES }).saved, []);
  const broken = saved([null, { language: 7 }, { path: TR_PATH }, { language: "tr", path: TR_PATH }]);
  assert.deepEqual(
    view({ saved: broken, languages: LANGUAGES }).saved.map((item) => item.language),
    ["tr"],
  );
  assert.deepEqual(view({ saved: { video_id: ID, translations: "tr" }, languages: LANGUAGES }).saved, []);
});

test("a saved translation can be shown while connected on a watch page", () => {
  const answer = saved([{ language: "tr", path: TR_PATH }]);
  const model = view({ saved: answer, languages: LANGUAGES });
  assert.equal(model.canShowSaved, true);
  // The video's tracks are not needed, nor the choices.
  assert.equal(view({ saved: answer, video: SILENT, choices: { ...DEFAULTS, subtitles: "none" } }).canShowSaved, true);
  assert.equal(view({ saved: answer, video: null }).canShowSaved, true);
});

test("a saved translation cannot be shown off a watch page or while not connected", () => {
  const answer = saved([{ language: "tr", path: TR_PATH }]);
  for (const playerPage of [false, undefined]) {
    const model = view({ saved: answer, languages: LANGUAGES, playerPage });
    assert.equal(model.canShowSaved, false, String(playerPage));
    assert.equal(model.saved.length, 1);
  }
  const offline = view({ saved: answer, languages: LANGUAGES, link: OFFLINE });
  assert.equal(offline.canShowSaved, false);
  assert.deepEqual(offline.saved, []);
  const newer = view({ saved: answer, languages: LANGUAGES, link: link({ protocol: 2 }) });
  assert.equal(newer.canShowSaved, false);
  assert.deepEqual(newer.saved, []);
  assert.equal(view({ saved: answer, videoId: null, video: null }).canShowSaved, false);
  assert.deepEqual(view({ saved: answer, videoId: null, video: null }).saved, []);
});

test("a job of the video that ran at the last poll and ended counts as ended", () => {
  const first = followJobs(new Set(), [job({ id: "j1", state: "translating" })], ID);
  assert.deepEqual([...first.running], ["j1"]);
  assert.equal(first.ended, false);
  const done = followJobs(first.running, [job({ id: "j1", state: "done" })], ID);
  assert.equal(done.ended, true);
  assert.deepEqual([...done.running], []);
  // A job that left the board ended too; jobs of other videos are not followed.
  assert.equal(followJobs(new Set(["j1"]), [], ID).ended, true);
  const other = followJobs(new Set(), [job({ id: "j2", video_id: OTHER, state: "queued" })], ID);
  assert.deepEqual([...other.running], []);
  // Jobs that ended before the panel saw them run are not news.
  assert.equal(followJobs(new Set(), [job({ id: "j3", state: "done" })], ID).ended, false);
});

test("a job the panel posted counts as ended even when it ended before the next poll", () => {
  // A saved translation is shown within milliseconds: no poll sees its job run.
  const watched = watchPosted(new Set(), job({ id: "j9", state: "queued" }), ID);
  const { ended, running } = followJobs(watched, [job({ id: "j9", state: "done" })], ID);
  assert.equal(ended, true);
  assert.deepEqual([...running], []);
  assert.deepEqual([...watchPosted(new Set(), job({ id: "j9", video_id: OTHER }), ID)], []);
  assert.deepEqual([...watchPosted(new Set(["j1"]), null, ID)], ["j1"]);
});
