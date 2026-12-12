/**
 * The service worker: keeps the toolbar icon lit while utmax-mcp answers, grey while not, and
 * asks the bridge for the subtitles the content script shows on YouTube's player.
 *
 * It refreshes the icon on install, at browser start, when a tab is activated and on a
 * 30-second alarm. The open panel refreshes it every second by itself. The content script
 * cannot reach the bridge, which refuses web origins, so it sends its request here. Listeners
 * are added at the top level, as Manifest V3 requires, so they wake the worker.
 */

import { createBridge } from "./lib/bridge.js";
import { normalizeChoices } from "./lib/choices.js";
import { iconPaths } from "./lib/icons.js";
import { isSubtitlesRequest, subtitlesReply } from "./lib/messages.js";
import { viewModel } from "./lib/view.js";

const ALARM = "utmax-icon";
const PERIOD_MINUTES = 0.5;
const STORAGE_KEY = "choices";

async function storedChoices() {
  const stored = await chrome.storage.local.get(STORAGE_KEY);
  return normalizeChoices(stored?.[STORAGE_KEY], []);
}

async function answerSubtitles(videoId) {
  try {
    const choices = await storedChoices();
    return await subtitlesReply(createBridge({ port: choices.port }), videoId);
  } catch (error) {
    console.debug("utmax: the subtitles were not asked for", error);
    return { ok: false };
  }
}

async function refreshIcon() {
  try {
    const choices = await storedChoices();
    const link = await createBridge({ port: choices.port }).status();
    const view = viewModel({ link, videoId: null, video: null, videoError: null, choices });
    await chrome.action.setIcon({ path: iconPaths(view.bulb === "on") });
  } catch (error) {
    console.debug("utmax: the icon was not refreshed", error);
  }
}

async function ensureAlarm() {
  try {
    if (!(await chrome.alarms.get(ALARM))) {
      await chrome.alarms.create(ALARM, { periodInMinutes: PERIOD_MINUTES });
    }
  } catch (error) {
    console.debug("utmax: the alarm was not set", error);
  }
}

chrome.runtime.onInstalled.addListener(() => {
  ensureAlarm();
  refreshIcon();
});

chrome.runtime.onStartup.addListener(() => {
  ensureAlarm();
  refreshIcon();
});

chrome.tabs.onActivated.addListener(() => {
  refreshIcon();
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM) {
    refreshIcon();
  }
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!isSubtitlesRequest(message, sender, chrome.runtime.id)) {
    return false;
  }
  answerSubtitles(message.videoId).then(sendResponse);
  // The answer comes later.
  return true;
});

// Alarms may be cleared when the browser restarts; set it again whenever the worker wakes.
ensureAlarm();
