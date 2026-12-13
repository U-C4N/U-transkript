#!/usr/bin/env node
/**
 * Renders the README's pictures from the Three.js scenes in this folder.
 *
 *   node docs/readme/render.mjs                  every picture
 *   node docs/readme/render.mjs hero             only the named ones
 *   node docs/readme/render.mjs hero --still 40  one frame as a PNG, to look at while working
 *   node docs/readme/render.mjs --serve          only serve the live page
 *
 * It needs Node 22 or newer, Chrome (or Edge) and ffmpeg, and no packages. It serves this
 * folder on a free port of 127.0.0.1, starts a headless Chrome, asks the page for every frame
 * over the DevTools protocol and hands the frames to ffmpeg, which writes an animated WebP.
 * The scenes load three.js and their fonts from cdn.jsdelivr.net, so it needs the network.
 *
 * CHROME names another browser binary and FFMPEG another ffmpeg.
 */

import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir, mkdtemp, readFile, rm, stat, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, extname, join, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPOSITORY = resolve(HERE, "..", "..");
const EXTENSION = join(REPOSITORY, "extension");

/** The pictures, in the order they are rendered. `panel` comes first: `extension` shows it. */
const PICTURES = ["panel", "hero", "extension", "architecture"];

/**
 * What the extension's panel shows in its picture: a video with four saved translations, of
 * which one after the other shows on the player, and a download that runs.
 */
const PANEL = {
  video: "aqz-KE-bpKQ",
  title: "A short history of the bicycle",
  // The saved translations in the order they show; the one that shows is listed first.
  languages: ["tr", "es", "ja", "de"],
  width: 340,
  scale: 2,
};

const TYPES = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".png": "image/png",
  ".svg": "image/svg+xml",
  ".webp": "image/webp",
};

// --- the command line ------------------------------------------------------------------------

function options(argv) {
  const parsed = { names: [], serve: false, still: null, out: HERE, quality: null, keep: false };
  for (let index = 0; index < argv.length; index += 1) {
    const word = argv[index];
    if (word === "--serve") {
      parsed.serve = true;
    } else if (word === "--keep") {
      parsed.keep = true;
    } else if (word === "--still" || word === "--out" || word === "--quality") {
      const value = argv[index + 1];
      if (value === undefined) {
        throw new Error(`${word} needs a value.`);
      }
      index += 1;
      if (word === "--out") {
        parsed.out = resolve(value);
      } else {
        const number = Number(value);
        if (!Number.isFinite(number) || number < 0) {
          throw new Error(`${word} needs a number, not ${value}.`);
        }
        parsed[word.slice(2)] = number;
      }
    } else if (PICTURES.includes(word)) {
      parsed.names.push(word);
    } else {
      throw new Error(`Unknown argument ${word}. The pictures are: ${PICTURES.join(", ")}.`);
    }
  }
  if (parsed.names.length === 0) {
    parsed.names = [...PICTURES];
  }
  parsed.names.sort((a, b) => PICTURES.indexOf(a) - PICTURES.indexOf(b));
  return parsed;
}

// --- the files, over HTTP --------------------------------------------------------------------

/** The file a request path names: under this folder, or under /extension/ the extension's. */
function fileFor(path) {
  const [root, rest] = path.startsWith("/extension/")
    ? [EXTENSION, path.slice("/extension/".length)]
    : [HERE, path.slice(1) || "index.html"];
  const file = resolve(root, rest);
  return file === root || file.startsWith(root + sep) ? file : null;
}

function serve() {
  const server = createServer(async (request, response) => {
    let path;
    try {
      path = decodeURIComponent(new URL(request.url, "http://localhost").pathname);
    } catch {
      path = null;
    }
    const file = path === null ? null : fileFor(path);
    try {
      if (file === null || !(await stat(file)).isFile()) {
        throw new Error("not a file");
      }
      const body = await readFile(file);
      response.writeHead(200, {
        "Content-Type": TYPES[extname(file)] ?? "application/octet-stream",
        "Cache-Control": "no-store",
      });
      response.end(body);
    } catch {
      response.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
      response.end("Not found\n");
    }
  });
  return new Promise((done, failed) => {
    server.once("error", failed);
    // Port 0: the system picks a free one.
    server.listen(0, "127.0.0.1", () => {
      done({ origin: `http://127.0.0.1:${server.address().port}`, close: () => server.close() });
    });
  });
}

// --- Chrome ----------------------------------------------------------------------------------

function findChrome() {
  const local = process.env.LOCALAPPDATA ?? "";
  const candidates = [
    process.env.CHROME,
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    local && join(local, "Google/Chrome/Application/chrome.exe"),
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
  ];
  const found = candidates.find((candidate) => candidate && existsSync(candidate));
  if (!found) {
    throw new Error("Chrome was not found. Set CHROME to the browser's binary.");
  }
  return found;
}

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

async function launchChrome() {
  const profile = await mkdtemp(join(tmpdir(), "utmax-readme-"));
  const child = spawn(
    findChrome(),
    [
      "--headless=new",
      "--remote-debugging-port=0",
      `--user-data-dir=${profile}`,
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-extensions",
      "--hide-scrollbars",
      "--mute-audio",
      "--force-device-scale-factor=1",
      "--force-color-profile=srgb",
      // WebGL without a graphics card, too.
      "--ignore-gpu-blocklist",
      "--enable-unsafe-swiftshader",
      "about:blank",
    ],
    { stdio: "ignore" },
  );
  let exited = false;
  child.once("exit", () => {
    exited = true;
  });
  const close = async () => {
    if (!exited) {
      child.kill();
      for (let waited = 0; !exited && waited < 5000; waited += 50) {
        await sleep(50);
      }
    }
    await rm(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 }).catch(
      () => {},
    );
  };
  // Chrome writes the port it chose, and the browser's DevTools path, into its profile.
  const portFile = join(profile, "DevToolsActivePort");
  for (let waited = 0; waited < 30000; waited += 100) {
    if (exited) {
      break;
    }
    if (existsSync(portFile)) {
      const [port, path] = (await readFile(portFile, "utf8")).split("\n");
      if (port && path) {
        return { url: `ws://127.0.0.1:${port.trim()}${path.trim()}`, close };
      }
    }
    await sleep(100);
  }
  await close();
  throw new Error("Chrome did not start its DevTools port.");
}

/**
 * A DevTools protocol client: send(method, params, session), once(event, session) and
 * on(event, session, handler).
 */
function connect(url) {
  const socket = new WebSocket(url);
  const pending = new Map();
  const waiting = [];
  const listeners = [];
  let last = 0;
  socket.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (message.id !== undefined) {
      const call = pending.get(message.id);
      pending.delete(message.id);
      if (message.error) {
        call?.failed(new Error(`${call.method}: ${message.error.message}`));
      } else {
        call?.done(message.result);
      }
      return;
    }
    for (let index = waiting.length - 1; index >= 0; index -= 1) {
      const waiter = waiting[index];
      if (waiter.event === message.method && waiter.session === message.sessionId) {
        waiting.splice(index, 1);
        waiter.done(message.params);
      }
    }
    for (const listener of listeners) {
      if (listener.event === message.method && listener.session === message.sessionId) {
        listener.handler(message.params);
      }
    }
  });
  const fail = (reason) => {
    for (const call of pending.values()) {
      call.failed(new Error(reason));
    }
    pending.clear();
  };
  socket.addEventListener("close", () => fail("Chrome closed the connection."));
  return new Promise((done, failed) => {
    socket.addEventListener("error", () => failed(new Error("Could not reach Chrome.")));
    socket.addEventListener("open", () => {
      done({
        send(method, params = {}, session = undefined) {
          last += 1;
          const id = last;
          return new Promise((callDone, callFailed) => {
            pending.set(id, { done: callDone, failed: callFailed, method });
            socket.send(JSON.stringify({ id, method, params, sessionId: session }));
          });
        },
        once(event, session = undefined) {
          return new Promise((eventDone) => {
            waiting.push({ event, session, done: eventDone });
          });
        },
        on(event, session, handler) {
          listeners.push({ event, session, handler });
        },
        close() {
          socket.close();
        },
      });
    });
  });
}

/** Opens `url` in a new tab of `width` by `height` CSS pixels and gives its session. */
async function openPage(browser, url, { width, height, scale = 1, before = null, dark = false }) {
  const { targetId } = await browser.send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await browser.send("Target.attachToTarget", { targetId, flatten: true });
  const send = (method, params) => browser.send(method, params, sessionId);
  await send("Page.enable");
  await send("Runtime.enable");
  // What the page complains about is shown: a shader that does not compile only says so there.
  browser.on("Runtime.exceptionThrown", sessionId, ({ exceptionDetails }) => {
    const text = exceptionDetails.exception?.description ?? exceptionDetails.text;
    console.error(`\nThe page threw: ${text}`);
  });
  browser.on("Runtime.consoleAPICalled", sessionId, ({ type, args }) => {
    if (type === "error" || type === "warning") {
      const text = args.map((arg) => arg.value ?? arg.description ?? "").join(" ");
      console.error(`\nThe page's console (${type}): ${text.slice(0, 2000)}`);
    }
  });
  await send("Emulation.setDeviceMetricsOverride", {
    width,
    height,
    deviceScaleFactor: scale,
    mobile: false,
  });
  await send("Emulation.setEmulatedMedia", {
    features: [{ name: "prefers-color-scheme", value: dark ? "dark" : "light" }],
  });
  if (before) {
    await send("Page.addScriptToEvaluateOnNewDocument", { source: before });
  }
  const loaded = browser.once("Page.loadEventFired", sessionId);
  await send("Page.navigate", { url });
  await loaded;
  return {
    send,
    /** The value of `expression` in the page; a promise is awaited. */
    async evaluate(expression) {
      const answer = await send("Runtime.evaluate", {
        expression,
        awaitPromise: true,
        returnByValue: true,
      });
      if (answer.exceptionDetails) {
        const details = answer.exceptionDetails;
        throw new Error(details.exception?.description ?? details.text);
      }
      return answer.result.value;
    },
    close: () => browser.send("Target.closeTarget", { targetId }),
  };
}

// --- ffmpeg ----------------------------------------------------------------------------------

function run(command, args) {
  return new Promise((done, failed) => {
    const child = spawn(command, args, { stdio: ["ignore", "ignore", "pipe"] });
    let errors = "";
    child.stderr.on("data", (chunk) => {
      errors = (errors + chunk).slice(-4000);
    });
    child.once("error", (error) => failed(new Error(`${command} did not start: ${error.message}`)));
    child.once("exit", (code) => {
      if (code === 0) {
        done();
      } else {
        failed(new Error(`${command} ended with ${code}:\n${errors}`));
      }
    });
  });
}

const frameName = (index) => `${String(index).padStart(4, "0")}.png`;

/** The frames of `folder` as one WebP: animated in a loop, or a still when there is one. */
async function encode(folder, info, target, quality) {
  const ffmpeg = process.env.FFMPEG ?? "ffmpeg";
  const still = info.frames === 1;
  await run(ffmpeg, [
    "-y",
    "-loglevel",
    "error",
    "-framerate",
    String(info.fps),
    "-i",
    join(folder, "%04d.png"),
    "-c:v",
    still ? "libwebp" : "libwebp_anim",
    "-lossless",
    "0",
    "-quality",
    String(quality ?? info.quality ?? 80),
    "-compression_level",
    "4",
    "-pix_fmt",
    "yuva420p",
    ...(still ? ["-frames:v", "1"] : ["-loop", "0"]),
    target,
  ]);
}

// --- the extension's panel -------------------------------------------------------------------

/** The answers of utmax-mcp's bridge while the translation into `showing` is on the player. */
function panelState(showing) {
  const { video, title, languages } = PANEL;
  const at = languages.indexOf(showing);
  // The server lists the translation used last first, so the others follow in that order.
  const order = languages.map((_, index) => languages[(at - index + languages.length) % languages.length]);
  const job = { video_id: video, title, subtitles: "translated", language: showing, files: [] };
  return {
    video,
    choices: { format: "mp4", subtitles: "translated", language: languages[0], overlay: true },
    status: {
      name: "utmax",
      version: "0.3.0",
      protocol: 1,
      download_dir: "~/Downloads/utmax",
      translation: { mode: "assistant", model: null, assistant_listening: true },
      jobs: [
        { ...job, id: "player", output: "player", state: "done", progress: 1, message: "showing on the video" },
        {
          ...job,
          id: "download",
          output: "mp4",
          state: "downloading",
          progress: 0.31,
          message: "downloading: 187.4 of 302.6 MB",
        },
      ],
    },
    videoAnswer: {
      video: { video_id: video, title, channel: "utmax", duration_seconds: 596 },
      tracks: [{ language_code: "en", language: "English", is_generated: false }],
    },
    saved: {
      video_id: video,
      showing,
      translations: order.map((language) => ({
        language,
        path: `~/Downloads/utmax/translations/${title} [${video}].${language}.srt`,
      })),
    },
  };
}

/**
 * Runs in the panel's page before its own scripts: stands in for Chrome's extension API and
 * for the bridge, so the real panel renders `state` and no request leaves the page.
 */
function panelStub(state) {
  return `(() => {
    const state = ${JSON.stringify(state)};
    const json = (body, status = 200) =>
      new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    const real = window.fetch.bind(window);
    window.fetch = async (input, init) => {
      const url = new URL(typeof input === "string" ? input : input.url, location.href);
      if (!url.pathname.startsWith("/v1/")) {
        return real(input, init);
      }
      if (url.pathname === "/v1/status") {
        return json(state.status);
      }
      if (url.pathname === "/v1/videos/" + state.video) {
        return json(state.videoAnswer);
      }
      if (url.pathname === "/v1/videos/" + state.video + "/translations") {
        return json(state.saved);
      }
      return json({ error: { message: "Not in this picture." } }, 404);
    };
    window.chrome = {
      tabs: {
        query: async () => [{ id: 1, url: "https://www.youtube.com/watch?v=" + state.video }],
        sendMessage: async () => ({}),
      },
      storage: { local: { get: async () => ({ choices: state.choices }), set: async () => {} } },
      runtime: { getURL: (path) => path },
      action: { setIcon: async () => {} },
    };
  })();`;
}

/** The real panel in each of its states, side by side in one PNG that `extension` shows. */
async function renderPanel(browser, origin, wanted) {
  const shots = [];
  let height = 0;
  for (const showing of PANEL.languages) {
    const page = await openPage(browser, `${origin}/extension/popup.html`, {
      width: PANEL.width,
      height: 700,
      scale: PANEL.scale,
      dark: true,
      before: panelStub(panelState(showing)),
    });
    try {
      // The bridge's own port must not be reached, whatever the page does.
      await page.send("Network.enable");
      await page.send("Network.setBlockedURLs", { urls: ["*://127.0.0.1:47813/*"] });
      const ready = `new Promise((done, failed) => {
        const started = Date.now();
        const look = () => {
          const pressed = document.querySelector('#saved-list [aria-pressed="true"]');
          const jobs = document.querySelectorAll("#jobs li.job").length;
          if (pressed && jobs === 2 && !document.getElementById("title").hidden) {
            document.fonts.ready.then(() =>
              done({
                height: Math.ceil(document.body.getBoundingClientRect().bottom),
                overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
              }),
            );
          } else if (Date.now() - started > 15000) {
            failed(new Error("The panel did not show its state."));
          } else {
            setTimeout(look, 50);
          }
        };
        look();
      })`;
      const size = await page.evaluate(ready);
      if (size.overflow > 0) {
        throw new Error(`The panel is ${size.overflow} pixels wider than its ${PANEL.width}.`);
      }
      height = Math.max(height, size.height);
      shots.push(page);
    } catch (error) {
      await page.close();
      throw error;
    }
  }
  const pictures = [];
  for (const page of shots) {
    const { data } = await page.send("Page.captureScreenshot", {
      format: "png",
      clip: { x: 0, y: 0, width: PANEL.width, height, scale: 1 },
      captureBeyondViewport: true,
    });
    pictures.push(`data:image/png;base64,${data}`);
    await page.close();
  }
  // Side by side on one canvas, in a page of our own.
  const page = await openPage(browser, "data:text/html,<title>panel</title>", {
    width: 400,
    height: 300,
  });
  try {
    const sheet = await page.evaluate(`(async () => {
      const pictures = ${JSON.stringify(pictures)};
      const images = await Promise.all(pictures.map((source) => new Promise((done, failed) => {
        const image = new Image();
        image.onload = () => done(image);
        image.onerror = () => failed(new Error("A picture of the panel did not load."));
        image.src = source;
      })));
      const canvas = document.createElement("canvas");
      canvas.width = images.reduce((sum, image) => sum + image.width, 0);
      canvas.height = images[0].height;
      const context = canvas.getContext("2d");
      let left = 0;
      for (const image of images) {
        context.drawImage(image, left, 0);
        left += image.width;
      }
      return canvas.toDataURL("image/png");
    })()`);
    const target = join(wanted.out, "panel.png");
    await writeFile(target, png(sheet));
    console.log(`${target}  ${PANEL.languages.length} states, ${PANEL.width}x${height} each`);
  } finally {
    await page.close();
  }
}

// --- the pictures ----------------------------------------------------------------------------

const png = (dataUrl) => Buffer.from(dataUrl.slice(dataUrl.indexOf(",") + 1), "base64");

async function renderScene(browser, origin, name, wanted) {
  const page = await openPage(browser, `${origin}/index.html?scene=${name}&capture=1`, {
    width: 1280,
    height: 720,
  });
  try {
    const info = await page.evaluate("window.art.ready");
    if (wanted.still !== null) {
      const index = Math.min(Math.round(wanted.still), info.frames - 1);
      const target = join(wanted.out, `${name}-${frameName(index)}`);
      await writeFile(target, png(await page.evaluate(`window.art.frame(${index})`)));
      console.log(`${target}  frame ${index} of ${info.frames} (${info.renderer})`);
      return;
    }
    const folder = await mkdtemp(join(tmpdir(), `utmax-${name}-`));
    try {
      for (let index = 0; index < info.frames; index += 1) {
        const frame = png(await page.evaluate(`window.art.frame(${index})`));
        await writeFile(join(folder, frameName(index)), frame);
        process.stdout.write(`\r${name}: frame ${index + 1} of ${info.frames}`);
      }
      const target = join(wanted.out, `${name}.webp`);
      await encode(folder, info, target, wanted.quality);
      const size = (await stat(target)).size;
      process.stdout.write(`\r${target}  ${info.width}x${info.height}, ${info.frames} frames, `);
      console.log(`${(size / 1024).toFixed(0)} KB (${info.renderer})`);
    } finally {
      if (wanted.keep) {
        console.log(`frames kept in ${folder}`);
      } else {
        await rm(folder, { recursive: true, force: true });
      }
    }
  } finally {
    await page.close();
  }
}

async function main() {
  const wanted = options(process.argv.slice(2));
  const server = await serve();
  if (wanted.serve) {
    console.log(`${server.origin}/  (Ctrl+C stops it)`);
    return;
  }
  await mkdir(wanted.out, { recursive: true });
  const chrome = await launchChrome();
  try {
    const browser = await connect(chrome.url);
    try {
      for (const name of wanted.names) {
        if (name === "panel") {
          await renderPanel(browser, server.origin, wanted);
        } else {
          await renderScene(browser, server.origin, name, wanted);
        }
      }
    } finally {
      browser.close();
    }
  } finally {
    await chrome.close();
    server.close();
  }
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
