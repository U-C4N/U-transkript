/**
 * The service worker: keeps the toolbar icon lit while utmax-mcp answers, grey while not.
 *
 * It refreshes the icon on install, at browser start, when a tab is activated and on a
 * 30-second alarm. The open panel refreshes it every second by itself. Listeners are added
 * at the top level, as Manifest V3 requires, so they wake the worker.
 */

import { createBridge } from "./lib/bridge.js";
import { normalizeChoices } from "./lib/choices.js";
import { iconPaths } from "./lib/icons.js";
import { viewModel } from "./lib/view.js";

const ALARM = "utmax-icon";
const PERIOD_MINUTES = 0.5;
const STORAGE_KEY = "choices";

async function refreshIcon() {
  try {
    const stored = await chrome.storage.local.get(STORAGE_KEY);
    const choices = normalizeChoices(stored?.[STORAGE_KEY], []);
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

// Alarms may be cleared when the browser restarts; set it again whenever the worker wakes.
ensureAlarm();
