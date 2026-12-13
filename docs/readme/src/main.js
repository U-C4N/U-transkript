/**
 * The page of the README's scenes: shows the scene the address names, live, or renders its
 * frames for render.mjs when the address says `capture=1`.
 */

import { createStage } from "./stage.js";

const SCENES = {
  hero: () => import("./hero.js"),
  extension: () => import("./extension.js"),
  architecture: () => import("./architecture.js"),
};

const query = new URLSearchParams(location.search);
const name = Object.hasOwn(SCENES, query.get("scene")) ? query.get("scene") : "hero";
const capture = query.get("capture") === "1";

document.body.classList.toggle("capture", capture);
for (const link of document.querySelectorAll("nav a")) {
  if (new URL(link.href).searchParams.get("scene") === name) {
    link.setAttribute("aria-current", "page");
  }
}

async function start() {
  const { picture } = await SCENES[name]();
  const stage = await createStage(document.getElementById("stage"), picture, { capture });
  if (!capture) {
    stage.play();
  }
  return stage;
}

const ready = start();

/** What render.mjs asks: `ready` gives the picture's size and frames, `frame(i)` a PNG. */
window.art = {
  ready: ready.then((stage) => stage.info),
  frame: (index) => ready.then((stage) => stage.frame(index)),
};
