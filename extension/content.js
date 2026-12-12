/**
 * The content script on www.youtube.com: shows the translated subtitles on YouTube's player.
 *
 * This file is the glue with the page and with chrome.*. What to ask and when, what to show
 * and what to keep are decided in lib/overlay.js, lib/cues.js and lib/keep.js.
 *
 * Content scripts that the manifest declares are classic scripts, so the modules are loaded
 * with import() from the extension's URL (they are web-accessible to youtube.com for this).
 * The script never talks to the bridge: it asks the service worker. Text from the server is
 * set with textContent, never as HTML (YouTube enforces Trusted Types).
 */

(async () => {
  const ELEMENT_ID = "utmax-subtitles";
  const CHOICES_KEY = "choices";
  const MEDIA_EVENTS = [
    "loadstart",
    "loadeddata",
    "play",
    "playing",
    "pause",
    "seeking",
    "seeked",
    "ratechange",
    "timeupdate",
    "emptied",
  ];

  let modules;
  try {
    const load = (name) => import(chrome.runtime.getURL(`lib/${name}.js`));
    const [overlay, keep, messages, choices, cues] = await Promise.all([
      load("overlay"),
      load("keep"),
      load("messages"),
      load("choices"),
      load("cues"),
    ]);
    modules = { overlay, keep, messages, choices, cues };
  } catch (error) {
    // The extension was reloaded or removed: this copy of the script stays quiet.
    console.debug("utmax: the subtitles on the player are off", error);
    return;
  }
  const { choicesChanged, createFollower, overlayText, watchVideoId } = modules.overlay;
  const { KEPT_KEY, keepTranslation, normalizeKept, recallKept } = modules.keep;
  const { isRefresh, SUBTITLES } = modules.messages;
  const { normalizeChoices } = modules.choices;
  const { nextChange } = modules.cues;
  // Past the moment a cue starts or ends, so the video's time has passed it when we look.
  const CHANGE_MARGIN_MS = 15;

  let alive = true;
  let enabled = true;
  let frame = 0;
  let timer = 0;
  let element = null;
  let line = null;
  let observed = null;
  const classObserver = new MutationObserver(() => wake());
  const sizeObserver = new ResizeObserver(() => wake());

  // --- chrome.* --------------------------------------------------------------------------------

  function invalidated(error) {
    return !chrome.runtime?.id || /context invalidated/i.test(String(error?.message ?? error));
  }

  function failed(error) {
    if (invalidated(error)) {
      shutdown();
    }
  }

  async function ask(videoId) {
    try {
      return await chrome.runtime.sendMessage({ type: SUBTITLES, videoId });
    } catch (error) {
      failed(error);
      return { ok: false };
    }
  }

  async function storedKept() {
    const stored = await chrome.storage.local.get(KEPT_KEY);
    return normalizeKept(stored?.[KEPT_KEY]);
  }

  async function recall(videoId) {
    try {
      const { cues, kept } = recallKept(await storedKept(), videoId);
      if (cues) {
        await chrome.storage.local.set({ [KEPT_KEY]: kept });
      }
      return cues;
    } catch (error) {
      failed(error);
      return null;
    }
  }

  async function remember(videoId, translation) {
    try {
      const kept = keepTranslation(await storedKept(), videoId, translation);
      await chrome.storage.local.set({ [KEPT_KEY]: kept });
    } catch (error) {
      failed(error);
    }
  }

  const follower = createFollower({ ask, recall, remember, render: () => wake() });

  function onStorage(changes, area) {
    if (area !== "local" || !changes[CHOICES_KEY]) {
      return;
    }
    const { oldValue, newValue } = changes[CHOICES_KEY];
    const change = choicesChanged(oldValue, newValue);
    enabled = change.overlay;
    if (change.portChanged) {
      follower.refresh();
    }
    wake();
  }

  function onMessage(message, sender, sendResponse) {
    if (!isRefresh(message, sender, chrome.runtime?.id)) {
      return false;
    }
    sendResponse({ ok: true });
    // A job was added: ask again, also for the video followed now.
    follower.follow(watchVideoId(location.href));
    wake();
    return false;
  }

  // --- the page --------------------------------------------------------------------------------

  function findPlayer() {
    return document.querySelector("#movie_player") ?? document.querySelector(".html5-video-player");
  }

  function makeElement() {
    element = document.createElement("div");
    element.id = ELEMENT_ID;
    element.hidden = true;
    line = document.createElement("span");
    element.append(line);
  }

  function watch(player) {
    if (observed === player) {
      return;
    }
    classObserver.disconnect();
    sizeObserver.disconnect();
    observed = player;
    if (player) {
      // The classes say when an ad plays and when the controls hide; the size follows
      // theatre and full-screen mode.
      classObserver.observe(player, { attributes: true, attributeFilter: ["class"] });
      sizeObserver.observe(player);
    }
  }

  /** Puts the line of this moment on the player; gives the milliseconds until it changes. */
  function update() {
    const pageVideoId = watchVideoId(location.href);
    if (pageVideoId !== follower.videoId) {
      // The URL changed without one of YouTube's navigation events.
      follower.follow(pageVideoId);
    }
    if (follower.cues.length === 0) {
      // Nothing to show for this video: leave YouTube's page alone.
      element?.remove();
      element = null;
      line = null;
      watch(null);
      return null;
    }
    const player = findPlayer();
    watch(player);
    if (!player) {
      element?.remove();
      return null;
    }
    const video = player.querySelector("video.html5-main-video") ?? player.querySelector("video");
    const text = overlayText({
      pageVideoId,
      cuesVideoId: follower.videoId,
      enabled,
      adShowing: player.classList.contains("ad-showing"),
      cues: follower.cues,
      time: video?.currentTime,
    });
    if (!element) {
      makeElement();
    }
    if (element.parentElement !== player) {
      player.append(element);
    }
    if (line.textContent !== (text ?? "")) {
      line.textContent = text ?? "";
    }
    element.hidden = text === null;
    element.dataset.controls = player.classList.contains("ytp-autohide") ? "hidden" : "shown";
    element.dataset.size = player.classList.contains("ytp-big-mode") ? "big" : "normal";
    const height = `${player.clientHeight}px`;
    if (element.style.getPropertyValue("--utmax-player-height") !== height) {
      element.style.setProperty("--utmax-player-height", height);
    }
    // While the video plays something to show, look again when the line changes; the media
    // events wake us for seeking, pausing and a new rate.
    if (!pageVideoId || !enabled || !video || video.paused) {
      return null;
    }
    const time = video.currentTime;
    const next = nextChange(follower.cues, time);
    if (next === null) {
      return null;
    }
    const rate = video.playbackRate > 0 ? video.playbackRate : 1;
    return ((next - time) * 1000) / rate;
  }

  function tick() {
    frame = 0;
    clearTimeout(timer);
    timer = 0;
    if (!alive) {
      return;
    }
    const delay = update();
    if (delay !== null) {
      timer = setTimeout(wake, Math.max(delay, 0) + CHANGE_MARGIN_MS);
    }
  }

  function wake() {
    if (alive && !frame) {
      frame = requestAnimationFrame(tick);
    }
  }

  function navigated() {
    const pageVideoId = watchVideoId(location.href);
    // update() may have followed the new URL already; the same video is not asked twice.
    if (pageVideoId !== follower.videoId) {
      follower.follow(pageVideoId);
    }
    wake();
  }

  function shutdown() {
    if (!alive) {
      return;
    }
    alive = false;
    follower.stop();
    cancelAnimationFrame(frame);
    frame = 0;
    clearTimeout(timer);
    timer = 0;
    classObserver.disconnect();
    sizeObserver.disconnect();
    document.removeEventListener("yt-navigate-finish", navigated);
    window.removeEventListener("popstate", navigated);
    document.removeEventListener("fullscreenchange", wake);
    for (const name of MEDIA_EVENTS) {
      document.removeEventListener(name, wake, true);
    }
    element?.remove();
    try {
      chrome.storage.onChanged.removeListener(onStorage);
      chrome.runtime.onMessage.removeListener(onMessage);
    } catch {
      // The extension's context is gone already.
    }
  }

  // --- start -----------------------------------------------------------------------------------

  try {
    const stored = await chrome.storage.local.get(CHOICES_KEY);
    enabled = normalizeChoices(stored?.[CHOICES_KEY], []).overlay;
    chrome.storage.onChanged.addListener(onStorage);
    chrome.runtime.onMessage.addListener(onMessage);
  } catch (error) {
    console.debug("utmax: the subtitles on the player are off", error);
    return;
  }
  document.addEventListener("yt-navigate-finish", navigated);
  window.addEventListener("popstate", navigated);
  document.addEventListener("fullscreenchange", wake);
  // Media events do not bubble; listening in the capture phase hears every video's.
  for (const name of MEDIA_EVENTS) {
    document.addEventListener(name, wake, true);
  }
  navigated();
})();
