import assert from "node:assert/strict";
import { test } from "node:test";

import { cueAt, nextChange, normalizeCues } from "../lib/cues.js";

const CUES = [
  { start: 1, end: 3, text: "one" },
  { start: 4, end: 6, text: "two" },
  { start: 6, end: 8, text: "three" },
];

test("cueAt before, between, inside and after the cues", () => {
  assert.equal(cueAt(CUES, 0), null);
  assert.equal(cueAt(CUES, 0.999), null);
  assert.equal(cueAt(CUES, 1.5), "one");
  assert.equal(cueAt(CUES, 3.5), null);
  assert.equal(cueAt(CUES, 5), "two");
  assert.equal(cueAt(CUES, 7.9), "three");
  assert.equal(cueAt(CUES, 8), null);
  assert.equal(cueAt(CUES, 1000), null);
});

test("cueAt at a boundary: a cue starts at its start and is over at its end", () => {
  assert.equal(cueAt(CUES, 1), "one");
  assert.equal(cueAt(CUES, 3), null);
  assert.equal(cueAt(CUES, 4), "two");
  assert.equal(cueAt(CUES, 6), "three");
});

test("cueAt with overlapping cues gives the one that started last", () => {
  const cues = [
    { start: 0, end: 10, text: "long" },
    { start: 2, end: 4, text: "short" },
    { start: 3, end: 5, text: "later" },
  ];
  assert.equal(cueAt(cues, 1), "long");
  assert.equal(cueAt(cues, 2.5), "short");
  assert.equal(cueAt(cues, 3.5), "later");
  assert.equal(cueAt(cues, 4.5), "later");
  assert.equal(cueAt(cues, 6), "long");
  assert.equal(cueAt(cues, 10), null);
});

test("cueAt with an empty list or a time that is not a number", () => {
  assert.equal(cueAt([], 1), null);
  assert.equal(cueAt(undefined, 1), null);
  assert.equal(cueAt(CUES, Number.NaN), null);
  assert.equal(cueAt(CUES, undefined), null);
  assert.equal(cueAt(CUES, "5"), null);
});

test("normalizeCues keeps the cues, sorted by start", () => {
  const raw = [
    { start: 4, end: 6, text: "two" },
    { start: 1, end: 3, text: "one", extra: true },
  ];
  assert.deepEqual(normalizeCues(raw), [
    { start: 1, end: 3, text: "one" },
    { start: 4, end: 6, text: "two" },
  ]);
});

test("normalizeCues leaves out entries that are not cues", () => {
  const raw = [
    null,
    "text",
    42,
    [],
    {},
    { start: "1", end: 2, text: "string start" },
    { start: 1, end: "2", text: "string end" },
    { start: 2, end: 2, text: "empty span" },
    { start: 3, end: 2, text: "backwards" },
    { start: -1, end: 2, text: "negative" },
    { start: Number.NaN, end: 2, text: "nan" },
    { start: 1, end: Number.POSITIVE_INFINITY, text: "endless" },
    { start: 1, end: 2, text: "" },
    { start: 1, end: 2, text: "   " },
    { start: 1, end: 2, text: 7 },
    { start: 1, end: 2 },
    { start: 5, end: 6, text: "kept" },
  ];
  assert.deepEqual(normalizeCues(raw), [{ start: 5, end: 6, text: "kept" }]);
  assert.deepEqual(normalizeCues(undefined), []);
  assert.deepEqual(normalizeCues({ cues: [] }), []);
});

test("normalizeCues does not change what it is given", () => {
  const raw = [
    { start: 4, end: 6, text: "two" },
    { start: 1, end: 3, text: "one" },
  ];
  normalizeCues(raw);
  assert.equal(raw[0].text, "two");
});

test("nextChange is the next moment the cue to show changes", () => {
  assert.equal(nextChange(CUES, 0), 1);
  assert.equal(nextChange(CUES, 1), 3);
  assert.equal(nextChange(CUES, 2.5), 3);
  assert.equal(nextChange(CUES, 3), 4);
  assert.equal(nextChange(CUES, 5), 6);
  assert.equal(nextChange(CUES, 6), 8);
  assert.equal(nextChange(CUES, 8), null);
  assert.equal(nextChange(CUES, 100), null);
});

test("nextChange with overlapping cues takes the nearest start or end", () => {
  const cues = [
    { start: 0, end: 10, text: "long" },
    { start: 2, end: 4, text: "short" },
  ];
  assert.equal(nextChange(cues, 1), 2);
  assert.equal(nextChange(cues, 3), 4);
  assert.equal(nextChange(cues, 5), 10);
});

test("nextChange with an empty list or a time that is not a number", () => {
  assert.equal(nextChange([], 1), null);
  assert.equal(nextChange(undefined, 1), null);
  assert.equal(nextChange(CUES, Number.NaN), null);
  assert.equal(nextChange(CUES, undefined), null);
});
