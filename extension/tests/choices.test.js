import assert from "node:assert/strict";
import { test } from "node:test";

import { DEFAULT_PORT } from "../lib/bridge.js";
import { DEFAULTS, normalizeChoices } from "../lib/choices.js";

const LANGUAGES = [
  { code: "en", name: "English", native: "English" },
  { code: "tr", name: "Turkish", native: "Türkçe" },
];

test("the defaults are MP4, the video's own subtitles, English, the bridge's port and the overlay on", () => {
  assert.deepEqual(DEFAULTS, {
    format: "mp4",
    subtitles: "original",
    language: "en",
    port: 47813,
    overlay: true,
  });
  assert.equal(DEFAULTS.port, DEFAULT_PORT);
});

test("nothing stored gives the defaults", () => {
  assert.deepEqual(normalizeChoices(undefined, LANGUAGES), DEFAULTS);
  assert.deepEqual(normalizeChoices(null, LANGUAGES), DEFAULTS);
  assert.deepEqual(normalizeChoices({}, LANGUAGES), DEFAULTS);
});

test("stored choices are kept", () => {
  const stored = { format: "mp3", subtitles: "translated", language: "tr", port: 5000, overlay: false };
  assert.deepEqual(normalizeChoices(stored, LANGUAGES), stored);
  assert.equal(normalizeChoices({ port: "5001" }, LANGUAGES).port, 5001);
  assert.equal(normalizeChoices({ subtitles: "none" }, LANGUAGES).subtitles, "none");
});

test("an unknown format, subtitle choice or language falls back to its default", () => {
  const stored = { format: "mkv", subtitles: "burned", language: "xx", port: 5000 };
  assert.deepEqual(normalizeChoices(stored, LANGUAGES), { ...DEFAULTS, port: 5000 });
  assert.equal(normalizeChoices({ language: "tr" }, undefined).language, "en");
});

test("a port outside 1 to 65535 gives 47813", () => {
  for (const port of [0, -1, 65536, 1.5, "abc", "", null, true]) {
    assert.equal(normalizeChoices({ port }, LANGUAGES).port, 47813, String(port));
  }
  assert.equal(normalizeChoices({ port: 1 }, LANGUAGES).port, 1);
  assert.equal(normalizeChoices({ port: 65535 }, LANGUAGES).port, 65535);
});

test("the overlay is on unless it was stored as off", () => {
  assert.equal(normalizeChoices({ overlay: false }, LANGUAGES).overlay, false);
  assert.equal(normalizeChoices({ overlay: true }, LANGUAGES).overlay, true);
  for (const overlay of [undefined, null, 0, "false", "no"]) {
    assert.equal(normalizeChoices({ overlay }, LANGUAGES).overlay, true, String(overlay));
  }
});
