import assert from "node:assert/strict";
import { test } from "node:test";

import { BridgeError } from "../lib/bridge.js";
import { isRefresh, isSubtitlesRequest, REFRESH, SUBTITLES, subtitlesReply } from "../lib/messages.js";

const ID = "aqz-KE-bpKQ";
const SELF = "abcdefghijklmnopabcdefghijklmnop";
const ANSWER = {
  video_id: ID,
  job_id: "c585",
  language: "en",
  complete: false,
  pending: true,
  cues: [{ start: 0.079, end: 2.559, text: "Hello, and welcome back." }],
};

function bridge(subtitles) {
  const calls = [];
  return {
    calls,
    async subtitles(videoId) {
      calls.push(videoId);
      return subtitles(videoId);
    },
  };
}

test("the message types", () => {
  assert.equal(SUBTITLES, "utmax:subtitles");
  assert.equal(REFRESH, "utmax:refresh");
});

test("only this extension's request for subtitles is answered", () => {
  const message = { type: SUBTITLES, videoId: ID };
  assert.equal(isSubtitlesRequest(message, { id: SELF, tab: { id: 3 } }, SELF), true);
  assert.equal(isSubtitlesRequest(message, { id: "another" }, SELF), false);
  assert.equal(isSubtitlesRequest(message, {}, SELF), false);
  assert.equal(isSubtitlesRequest(message, undefined, SELF), false);
  assert.equal(isSubtitlesRequest({ type: "other", videoId: ID }, { id: SELF }, SELF), false);
  assert.equal(isSubtitlesRequest({ type: SUBTITLES }, { id: SELF }, SELF), false);
  assert.equal(isSubtitlesRequest(null, { id: SELF }, SELF), false);
});

test("only this extension's refresh is followed", () => {
  assert.equal(isRefresh({ type: REFRESH }, { id: SELF }, SELF), true);
  assert.equal(isRefresh({ type: REFRESH }, { id: "another" }, SELF), false);
  assert.equal(isRefresh({ type: SUBTITLES }, { id: SELF }, SELF), false);
  assert.equal(isRefresh(undefined, { id: SELF }, SELF), false);
});

test("the reply carries the server's answer", async () => {
  const fake = bridge(() => ANSWER);
  assert.deepEqual(await subtitlesReply(fake, ID), { ok: true, subtitles: ANSWER });
  assert.deepEqual(fake.calls, [ID]);
});

test("an older server without the route is no subtitles", async () => {
  const fake = bridge(() => null);
  assert.deepEqual(await subtitlesReply(fake, ID), { ok: true, subtitles: null });
});

test("a failure is not ok", async () => {
  const offline = bridge(() => {
    throw new BridgeError("utmax-mcp did not answer on port 47813.");
  });
  assert.deepEqual(await subtitlesReply(offline, ID), { ok: false });
  const broken = bridge(() => {
    throw new TypeError("boom");
  });
  assert.deepEqual(await subtitlesReply(broken, ID), { ok: false });
});

test("a video id that is not valid is not asked", async () => {
  const fake = bridge(() => ANSWER);
  for (const videoId of ["short", "../v1/status", "", null, 42]) {
    assert.deepEqual(await subtitlesReply(fake, videoId), { ok: false }, String(videoId));
  }
  assert.deepEqual(fake.calls, []);
});
