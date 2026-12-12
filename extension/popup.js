/**
 * The toolbar panel: reads the tab's video, polls utmax-mcp's bridge and renders viewModel().
 *
 * What shows is decided by lib/view.js. This file only fetches, stores, posts and puts the
 * model into the page. Text from the server or from YouTube is set with textContent only.
 * After it posted a translation it tells the tab's content script, which shows the
 * translation on YouTube's player. It lists the video's saved translations, and a click on one
 * shows it on the player.
 */

import { createBridge, mayPass } from "./lib/bridge.js";
import { DEFAULTS, normalizeChoices } from "./lib/choices.js";
import { iconPaths } from "./lib/icons.js";
import { REFRESH } from "./lib/messages.js";
import { onPlayerPage } from "./lib/overlay.js";
import { videoIdFromUrl } from "./lib/video.js";
import { actionErrorText, COPY, languageLabel, viewModel } from "./lib/view.js";

const POLL_MS = 1000;
const STATUS_TIMEOUT_MS = 3000;
// GET /v1/videos asks YouTube; the bridge allows a connection 30 s of silence.
const ACTION_TIMEOUT_MS = 30000;
const VIDEO_RETRY_MS = 5000;
const COPIED_MS = 1500;
const STORAGE_KEY = "choices";
const SEPARATOR = "──────────";
const ENGLISH = { code: "en", name: "English", native: "English" };
const ENDED = new Set(["done", "failed", "cancelled"]);

const $ = (id) => document.getElementById(id);

const page = {
  bulb: $("bulb"),
  bulbLabel: $("bulb-label"),
  title: $("title"),
  notice: $("notice"),
  language: $("language"),
  download: $("download"),
  subtitlesOnly: $("subtitles-only"),
  showOnVideo: $("show-on-video"),
  overlay: $("overlay"),
  saved: $("saved"),
  savedList: $("saved-list"),
  actionError: $("action-error"),
  jobs: $("jobs"),
  translation: $("translation"),
  port: $("port"),
  formats: [...document.querySelectorAll('input[name="format"]')],
  subtitles: [...document.querySelectorAll('input[name="subtitles"]')],
};

const state = {
  languages: [ENGLISH],
  choices: { ...DEFAULTS },
  tabId: null,
  videoId: null,
  // A watch page where the content script shows the subtitles on the player.
  playerPage: false,
  // The tab's content script did not answer: the tab was open before the extension loaded.
  reloadTab: false,
  video: null,
  videoError: null,
  videoLoading: false,
  videoRetryAt: 0,
  // The answer of GET /v1/videos/{id}/translations: the video's saved translations.
  saved: null,
  savedWanted: true,
  savedLoading: false,
  savedRetryAt: 0,
  // The jobs of the tab's video that ran at the last poll: when one ends, the list is asked again.
  running: new Set(),
  link: { connected: false, status: null },
  generation: 0,
  bridge: null,
  actions: null,
  posting: false,
  actionError: null,
  // The body of the job whose posting failed, if that is what failed.
  actionRequest: null,
  copied: null,
  icon: null,
};

let timer = null;
let polling = false;
let pollAgain = false;
let savedKey = null;
const jobItems = new Map();

// --- small helpers ---------------------------------------------------------------------------

function show(element, text) {
  element.textContent = text ?? "";
  element.hidden = text === null || text === undefined || text === "";
}

function rawJob(id) {
  const jobs = state.link.status?.jobs;
  return Array.isArray(jobs) ? jobs.find((job) => job.id === id) : undefined;
}

function model() {
  return viewModel({
    link: state.link,
    videoId: state.videoId,
    video: state.video,
    videoError: state.videoError,
    choices: state.choices,
    playerPage: state.playerPage,
    reloadTab: state.reloadTab,
    saved: state.saved,
    languages: state.languages,
  });
}

// --- storage, tab and languages --------------------------------------------------------------

async function activeTab() {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    return tab ?? null;
  } catch {
    return null;
  }
}

async function storedChoices() {
  try {
    const stored = await chrome.storage.local.get(STORAGE_KEY);
    return stored?.[STORAGE_KEY];
  } catch {
    return undefined;
  }
}

async function loadLanguages() {
  try {
    const response = await fetch(chrome.runtime.getURL("languages.json"));
    const languages = await response.json();
    if (Array.isArray(languages) && languages.length > 0) {
      return languages;
    }
  } catch {
    // Fall back to English alone.
  }
  return [ENGLISH];
}

function save() {
  chrome.storage.local.set({ [STORAGE_KEY]: state.choices }).catch(() => {});
}

// --- the bridge ------------------------------------------------------------------------------

function connect() {
  state.generation += 1;
  state.bridge = createBridge({ port: state.choices.port, timeoutMs: STATUS_TIMEOUT_MS });
  state.actions = createBridge({ port: state.choices.port, timeoutMs: ACTION_TIMEOUT_MS });
  state.link = { connected: false, status: null };
  state.video = null;
  state.videoError = null;
  state.videoLoading = false;
  state.videoRetryAt = 0;
  state.saved = null;
  state.savedWanted = true;
  state.savedRetryAt = 0;
  state.running = new Set();
  poll();
}

async function poll() {
  if (polling) {
    pollAgain = true;
    return;
  }
  polling = true;
  clearTimeout(timer);
  try {
    const generation = state.generation;
    const link = await state.bridge.status();
    if (generation === state.generation) {
      state.link = link;
      const current = model();
      setIcon(current.bulb === "on");
      loadVideo(current.bulb === "on");
      if (jobEnded(link.status)) {
        state.savedWanted = true;
      }
      loadSaved(current.bulb === "on");
      render();
    }
  } finally {
    polling = false;
    if (pollAgain) {
      pollAgain = false;
      poll();
    } else {
      timer = setTimeout(poll, POLL_MS);
    }
  }
}

function setIcon(connected) {
  if (state.icon === connected) {
    return;
  }
  state.icon = connected;
  chrome.action.setIcon({ path: iconPaths(connected) }).catch(() => {
    state.icon = null;
  });
}

function loadVideo(connected) {
  if (!connected || !state.videoId || state.video || state.videoLoading) {
    return;
  }
  // A refusal stays; a failure that may pass (such as YouTube not answering) is asked again.
  if ((state.videoError && !mayPass(state.videoError)) || Date.now() < state.videoRetryAt) {
    return;
  }
  const generation = state.generation;
  const videoId = state.videoId;
  state.videoLoading = true;
  state.actions
    .video(videoId)
    .then(
      (answer) => {
        if (generation === state.generation) {
          state.video = answer;
          state.videoError = null;
        }
      },
      (error) => {
        if (generation !== state.generation) {
          return;
        }
        if (mayPass(error)) {
          // Not answered in time, the connection dropped, or YouTube failed: ask again later.
          state.videoRetryAt = Date.now() + VIDEO_RETRY_MS;
        }
        if (error?.status !== 0) {
          state.videoError = error;
        }
      },
    )
    .finally(() => {
      if (generation === state.generation) {
        state.videoLoading = false;
        render();
      }
    });
}

/** Whether a job of the tab's video ended (or left the board) since the last poll. */
function jobEnded(status) {
  const jobs = Array.isArray(status?.jobs) ? status.jobs : [];
  const running = new Set(
    jobs
      .filter((job) => job.video_id === state.videoId && !ENDED.has(job.state))
      .map((job) => job.id),
  );
  const ended = [...state.running].some((id) => !running.has(id));
  state.running = running;
  return ended;
}

/**
 * Asks for the saved translations of the tab's video when they are wanted: when the panel
 * opens on a video, after a job it posted, and when a job of the video ends.
 */
function loadSaved(connected) {
  if (!connected || !state.videoId || !state.savedWanted || state.savedLoading) {
    return;
  }
  if (Date.now() < state.savedRetryAt) {
    return;
  }
  const generation = state.generation;
  state.savedWanted = false;
  state.savedLoading = true;
  state.bridge
    .translations(state.videoId)
    .then(
      (answer) => {
        if (generation === state.generation) {
          state.saved = answer;
        }
      },
      (error) => {
        if (generation === state.generation && mayPass(error)) {
          // Not answered in time, or utmax-mcp failed: ask again later.
          state.savedWanted = true;
          state.savedRetryAt = Date.now() + VIDEO_RETRY_MS;
        }
      },
    )
    .finally(() => {
      if (generation === state.generation) {
        state.savedLoading = false;
        render();
      }
    });
}

function wantSaved() {
  state.savedWanted = true;
  state.savedRetryAt = 0;
  loadSaved(model().bulb === "on");
}

async function act(request, body = null) {
  if (state.posting) {
    return;
  }
  state.posting = true;
  state.actionError = null;
  state.actionRequest = null;
  render();
  try {
    await request();
  } catch (error) {
    state.actionError = error;
    state.actionRequest = body;
  } finally {
    state.posting = false;
    render();
    poll();
  }
}

/**
 * Tells the tab's content script to ask for the subtitles now.
 *
 * Chrome puts the content script only into tabs loaded after the extension was installed or
 * reloaded; in a tab that was open before, nobody answers and nothing would show on the
 * player, so on a watch page the panel asks for the tab to be reloaded.
 */
async function refreshTab() {
  if (state.tabId === null) {
    return;
  }
  try {
    await chrome.tabs.sendMessage(state.tabId, { type: REFRESH });
    state.reloadTab = false;
  } catch {
    state.reloadTab = state.playerPage;
  }
}

function post(body) {
  act(async () => {
    await state.actions.addJob(body);
    wantSaved();
    if (body.subtitles === "translated") {
      await refreshTab();
    }
  }, body);
}

function postJob(output, subtitles) {
  const body = { video: state.videoId, output, subtitles };
  if (subtitles === "translated") {
    body.language = state.choices.language;
  }
  post(body);
}

/**
 * Shows the translation into `language` on the player: "Show on video" and a saved
 * translation both post this job. Only the checkbox of the choices changes.
 */
function showOnVideo(language) {
  if (!state.choices.overlay) {
    choose({ overlay: true });
  }
  post({ video: state.videoId, output: "player", subtitles: "translated", language });
}

function downloadAgain(id) {
  const job = rawJob(id);
  if (!job) {
    return;
  }
  const body = {
    video: job.video_id,
    output: job.output,
    subtitles: job.subtitles,
    overwrite: true,
  };
  if (job.subtitles === "translated" && job.language) {
    body.language = job.language;
  }
  post(body);
}

async function copyPath(id, path) {
  try {
    await navigator.clipboard.writeText(path);
  } catch (error) {
    state.actionError = error;
    state.actionRequest = null;
    render();
    return;
  }
  state.copied = id;
  render();
  setTimeout(() => {
    if (state.copied === id) {
      state.copied = null;
      render();
    }
  }, COPIED_MS);
}

// --- rendering -------------------------------------------------------------------------------

function fillStaticText() {
  for (const element of document.querySelectorAll("[data-copy]")) {
    const text = COPY[element.dataset.copy];
    if (typeof text === "string") {
      element.textContent = text;
    }
  }
}

function fillLanguages() {
  page.language.replaceChildren();
  state.languages.forEach((language, index) => {
    const option = document.createElement("option");
    option.value = language.code;
    option.textContent = languageLabel(language);
    page.language.append(option);
    if (index === 0 && state.languages.length > 1) {
      const separator = document.createElement("option");
      separator.disabled = true;
      separator.textContent = SEPARATOR;
      page.language.append(separator);
    }
  });
}

function element(tag, className, ...children) {
  const made = document.createElement(tag);
  if (className) {
    made.className = className;
  }
  made.append(...children);
  return made;
}

function button(action, text = "") {
  const made = element("button", "small", text);
  made.type = "button";
  made.dataset.action = action;
  return made;
}

function newJobItem(id) {
  const parts = {
    title: element("span", "job-title"),
    label: element("span", "job-label"),
    progress: element("progress"),
    percent: element("span", "job-percent"),
    message: element("p", "job-message"),
    error: element("p", "job-error error"),
    path: element("code"),
    copy: button("copy"),
    again: button("again", COPY.again),
    cancel: button("cancel", COPY.cancel),
  };
  parts.progress.max = 100;
  parts.bar = element("div", "job-bar", parts.progress, parts.percent);
  parts.pathRow = element("div", "job-path", parts.path, parts.copy);
  parts.actions = element("div", "job-actions", parts.again, parts.cancel);
  parts.item = element(
    "li",
    "job",
    element("div", "job-head", parts.title, parts.label),
    parts.bar,
    parts.message,
    parts.error,
    parts.pathRow,
    parts.actions,
  );
  parts.item.dataset.id = id;
  return parts;
}

function renderJob(parts, job) {
  parts.item.dataset.state = rawJob(job.id)?.state ?? "";
  parts.title.textContent = job.title ?? "";
  parts.title.title = job.title ?? "";
  parts.label.textContent = job.label ?? "";
  parts.bar.hidden = !job.canCancel;
  if (job.percent === null) {
    parts.progress.removeAttribute("value");
    parts.percent.textContent = "";
  } else {
    parts.progress.value = job.percent;
    parts.percent.textContent = `${job.percent}%`;
  }
  show(parts.message, job.message);
  show(parts.error, job.error);
  parts.pathRow.hidden = !job.path;
  parts.path.textContent = job.path ?? "";
  parts.path.title = job.path ?? "";
  parts.copy.textContent = state.copied === job.id ? COPY.copied : COPY.copy;
  parts.again.hidden = !job.canRetry;
  parts.cancel.hidden = !job.canCancel;
  parts.again.disabled = state.posting;
  parts.cancel.disabled = state.posting;
  parts.actions.hidden = !job.canRetry && !job.canCancel;
}

function renderJobs(jobs) {
  const ids = new Set(jobs.map((job) => job.id));
  for (const [id, parts] of jobItems) {
    if (!ids.has(id)) {
      parts.item.remove();
      jobItems.delete(id);
    }
  }
  jobs.forEach((job, index) => {
    let parts = jobItems.get(job.id);
    if (!parts) {
      parts = newJobItem(job.id);
      jobItems.set(job.id, parts);
    }
    renderJob(parts, job);
    // Move an item only when it is out of place, so a button under the pointer stays put.
    if (page.jobs.children[index] !== parts.item) {
      page.jobs.insertBefore(parts.item, page.jobs.children[index] ?? null);
    }
  });
}

function renderSaved(view) {
  page.saved.hidden = view.saved.length === 0;
  const key = JSON.stringify(view.saved);
  // Rebuild the buttons only when the list changed, so a button under the pointer stays put.
  if (key !== savedKey) {
    savedKey = key;
    page.savedList.replaceChildren(
      ...view.saved.map((item) => {
        const made = element("button", "small saved-language", item.label);
        made.type = "button";
        made.dataset.language = item.language;
        made.title = item.path ?? "";
        made.setAttribute("aria-pressed", String(item.showing));
        return made;
      }),
    );
  }
  for (const made of page.savedList.children) {
    made.disabled = !view.canShowSaved || state.posting;
  }
}

function render() {
  const view = model();
  page.bulb.dataset.state = view.bulb;
  page.bulb.setAttribute("aria-label", view.bulbLabel);
  page.bulbLabel.textContent = view.bulbLabel;
  show(page.title, view.title);
  show(page.notice, view.notice);
  renderSaved(view);

  for (const radio of page.formats) {
    radio.checked = radio.value === state.choices.format;
    radio.disabled = !view.canChoose;
  }
  for (const radio of page.subtitles) {
    radio.checked = radio.value === view.subtitles;
    radio.disabled = radio.value === "none" ? !view.canChoose : !view.canOriginal;
  }
  if (page.language.value !== state.choices.language) {
    page.language.value = state.choices.language;
  }
  page.language.disabled = !view.canOriginal;

  page.download.disabled = !view.canDownload || state.posting;
  page.subtitlesOnly.disabled = !view.canSubtitlesOnly || state.posting;
  page.showOnVideo.disabled = !view.canShowOnVideo || state.posting;
  page.overlay.checked = state.choices.overlay;
  show(page.actionError, actionErrorText(state.actionError, state.actionRequest));

  renderJobs(view.jobs);
  show(page.translation, view.translation);
}

// --- events ----------------------------------------------------------------------------------

function choose(change) {
  state.choices = normalizeChoices({ ...state.choices, ...change }, state.languages);
  state.actionError = null;
  save();
  render();
}

for (const radio of page.formats) {
  radio.addEventListener("change", () => choose({ format: radio.value }));
}
for (const radio of page.subtitles) {
  radio.addEventListener("change", () => choose({ subtitles: radio.value }));
}
page.language.addEventListener("change", () => {
  choose({ language: page.language.value, subtitles: "translated" });
});

page.download.addEventListener("click", () => {
  postJob(state.choices.format, model().subtitles);
});
page.subtitlesOnly.addEventListener("click", () => {
  postJob("subtitles", model().subtitles);
});
page.showOnVideo.addEventListener("click", () => showOnVideo(state.choices.language));
page.savedList.addEventListener("click", (event) => {
  const language = event.target.closest("button[data-language]")?.dataset.language;
  if (language && model().canShowSaved) {
    showOnVideo(language);
  }
});
page.overlay.addEventListener("change", () => choose({ overlay: page.overlay.checked }));

page.jobs.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-action]");
  const id = button?.closest("li.job")?.dataset.id;
  if (!button || !id) {
    return;
  }
  const action = button.dataset.action;
  if (action === "cancel") {
    act(() => state.actions.cancelJob(id));
  } else if (action === "again") {
    downloadAgain(id);
  } else if (action === "copy") {
    const path = rawJob(id)?.path;
    if (path) {
      copyPath(id, path);
    }
  }
});

page.port.addEventListener("change", () => {
  const wanted = page.port.value.trim();
  const choices = normalizeChoices({ ...state.choices, port: wanted }, state.languages);
  if (String(choices.port) !== wanted) {
    // Not a port from 1 to 65535: keep the one in use.
    page.port.value = String(state.choices.port);
    return;
  }
  if (choices.port === state.choices.port) {
    return;
  }
  state.choices = choices;
  save();
  connect();
});

// --- start -----------------------------------------------------------------------------------

async function start() {
  fillStaticText();
  const [tab, stored, languages] = await Promise.all([
    activeTab(),
    storedChoices(),
    loadLanguages(),
  ]);
  state.languages = languages;
  state.tabId = typeof tab?.id === "number" ? tab.id : null;
  state.videoId = videoIdFromUrl(tab?.url ?? null);
  state.playerPage = onPlayerPage(tab?.url ?? null);
  state.choices = normalizeChoices(stored, languages);
  fillLanguages();
  page.port.value = String(state.choices.port);
  connect();
}

start();
