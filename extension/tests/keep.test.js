import assert from "node:assert/strict";
import { test } from "node:test";

import { KEEP_VIDEOS, KEPT_KEY, keepTranslation, normalizeKept, recallKept } from "../lib/keep.js";

const CUES = [{ start: 0, end: 2, text: "Merhaba" }];

function entry(n) {
  return { videoId: `video${String(n).padStart(6, "0")}`, language: "tr", cues: CUES };
}

test("the translations of the 10 videos shown last are kept under their own key", () => {
  assert.equal(KEEP_VIDEOS, 10);
  assert.equal(KEPT_KEY, "subtitles");
});

test("normalizeKept keeps well-formed entries and drops the rest", () => {
  const stored = [
    entry(1),
    { videoId: "short", language: "tr", cues: CUES },
    { videoId: "video000002", language: "tr", cues: [] },
    { videoId: "video000003", language: "tr", cues: [{ start: 1, end: 0, text: "x" }] },
    { videoId: "video000004", language: null, cues: CUES },
    { ...entry(1), language: "de" },
    null,
    "text",
  ];
  assert.deepEqual(normalizeKept(stored), [entry(1), { ...entry(4), language: null }]);
  assert.deepEqual(normalizeKept(undefined), []);
  assert.deepEqual(normalizeKept({ videoId: "video000001" }), []);
});

test("normalizeKept keeps at most 10 videos", () => {
  const stored = Array.from({ length: 12 }, (_, n) => entry(n));
  assert.deepEqual(normalizeKept(stored), stored.slice(0, 10));
});

test("keepTranslation puts the video first and replaces what was kept for it", () => {
  const kept = [entry(1), entry(2)];
  const other = [{ start: 1, end: 2, text: "Hallo" }];
  const next = keepTranslation(kept, "video000002", { language: "de", cues: other });
  assert.deepEqual(next, [{ videoId: "video000002", language: "de", cues: other }, entry(1)]);
  assert.deepEqual(kept, [entry(1), entry(2)]);
});

test("keepTranslation forgets the video shown longest ago beyond 10", () => {
  const kept = Array.from({ length: 10 }, (_, n) => entry(n));
  const next = keepTranslation(kept, "video000099", { language: "tr", cues: CUES });
  assert.equal(next.length, 10);
  assert.equal(next[0].videoId, "video000099");
  assert.equal(next.at(-1).videoId, "video000008");
});

test("keepTranslation keeps nothing without cues", () => {
  const kept = [entry(1)];
  assert.deepEqual(keepTranslation(kept, "video000002", { language: "tr", cues: [] }), kept);
});

test("recallKept gives the cues and moves the video to the front", () => {
  const kept = [entry(1), entry(2), entry(3)];
  const recalled = recallKept(kept, "video000003");
  assert.deepEqual(recalled.cues, CUES);
  assert.deepEqual(
    recalled.kept.map((item) => item.videoId),
    ["video000003", "video000001", "video000002"],
  );
});

test("recallKept of a video that is not kept gives null and the list unchanged", () => {
  const kept = [entry(1)];
  assert.deepEqual(recallKept(kept, "video000009"), { cues: null, kept });
  assert.deepEqual(recallKept([], null), { cues: null, kept: [] });
});
