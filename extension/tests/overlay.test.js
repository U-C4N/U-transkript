import assert from "node:assert/strict";
import { test } from "node:test";

import {
  choicesChanged,
  createFollower,
  MAX_FAILURES,
  onPlayerPage,
  overlayText,
  POLL_MS,
  watchVideoId,
} from "../lib/overlay.js";

const ID = "aqz-KE-bpKQ";
const OTHER = "jNQXAC9IVRw";
const LINES = [
  { start: 0.079, end: 2.559, text: "Hello, and welcome back." },
  { start: 2.559, end: 5, text: "And it works." },
];
const KEPT = [{ start: 0, end: 3, text: "Kept line." }];

function answer(overrides) {
  return {
    ok: true,
    subtitles: {
      video_id: ID,
      job_id: "c585",
      language: "en",
      complete: false,
      pending: false,
      cues: LINES,
      ...overrides,
    },
  };
}

const NONE = {
  ok: true,
  subtitles: { video_id: ID, job_id: null, language: null, complete: false, pending: false, cues: [] },
};
const FAILED = { ok: false };

function deferred() {
  let resolve;
  const promise = new Promise((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

const flush = async () => {
  for (let round = 0; round < 5; round += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }
};

/** A follower with fake asking, storage and timers. `replies` are answered in turn. */
function harness({ replies = [], kept = {} } = {}) {
  const asks = [];
  const remembered = [];
  const recalled = [];
  const timers = new Map();
  let nextTimer = 1;
  let rendered = 0;
  const follower = createFollower({
    async ask(videoId) {
      asks.push(videoId);
      const reply = replies.shift();
      if (reply === undefined) {
        return FAILED;
      }
      return typeof reply === "function" ? reply(videoId) : reply;
    },
    async recall(videoId) {
      recalled.push(videoId);
      return kept[videoId] ?? null;
    },
    async remember(videoId, translation) {
      remembered.push({ videoId, ...translation });
    },
    render() {
      rendered += 1;
    },
    setTimer(fn, ms) {
      const id = nextTimer;
      nextTimer += 1;
      timers.set(id, { fn, ms });
      return id;
    },
    clearTimer(id) {
      timers.delete(id);
    },
  });
  return {
    follower,
    asks,
    remembered,
    recalled,
    timers,
    get rendered() {
      return rendered;
    },
    async fire() {
      const [[id, timer]] = [...timers];
      timers.delete(id);
      timer.fn();
      await flush();
    },
  };
}

test("the intervals", () => {
  assert.equal(POLL_MS, 2000);
  assert.ok(MAX_FAILURES >= 1);
});

test("watchVideoId knows the watch and live pages and nothing else", () => {
  assert.equal(watchVideoId(`https://www.youtube.com/watch?v=${ID}`), ID);
  assert.equal(watchVideoId(`https://www.youtube.com/watch?list=PL1&v=${ID}&t=30s`), ID);
  assert.equal(watchVideoId(`https://www.youtube.com/live/${ID}`), ID);
  for (const url of [
    "https://www.youtube.com/",
    "https://www.youtube.com/results?search_query=x",
    `https://www.youtube.com/shorts/${ID}`,
    `https://www.youtube.com/embed/${ID}`,
    "https://www.youtube.com/watch?v=short",
    `https://example.com/watch?v=${ID}`,
    "",
    undefined,
  ]) {
    assert.equal(watchVideoId(url), null, String(url));
  }
});

test("onPlayerPage is a watch or live page on www.youtube.com, where the overlay shows", () => {
  assert.equal(onPlayerPage(`https://www.youtube.com/watch?v=${ID}`), true);
  assert.equal(onPlayerPage(`https://www.youtube.com/live/${ID}`), true);
  for (const url of [
    `https://www.youtube.com/shorts/${ID}`,
    `https://www.youtube.com/embed/${ID}`,
    `https://m.youtube.com/watch?v=${ID}`,
    `https://music.youtube.com/watch?v=${ID}`,
    `https://youtu.be/${ID}`,
    "https://www.youtube.com/",
    null,
  ]) {
    assert.equal(onPlayerPage(url), false, String(url));
  }
});

test("overlayText shows the cue at the video's time", () => {
  const shown = { pageVideoId: ID, cuesVideoId: ID, enabled: true, adShowing: false, cues: LINES };
  assert.equal(overlayText({ ...shown, time: 1 }), "Hello, and welcome back.");
  assert.equal(overlayText({ ...shown, time: 3 }), "And it works.");
  assert.equal(overlayText({ ...shown, time: 9 }), null);
  assert.equal(overlayText({ ...shown, cues: [], time: 1 }), null);
});

test("overlayText is hidden with the checkbox off, during an ad, off a watch page and for another video", () => {
  const shown = { pageVideoId: ID, cuesVideoId: ID, enabled: true, adShowing: false, cues: LINES, time: 1 };
  assert.equal(overlayText({ ...shown, enabled: false }), null);
  assert.equal(overlayText({ ...shown, adShowing: true }), null);
  assert.equal(overlayText({ ...shown, pageVideoId: null }), null);
  assert.equal(overlayText({ ...shown, pageVideoId: OTHER }), null);
  assert.equal(overlayText({ ...shown, pageVideoId: null, cuesVideoId: null }), null);
});

test("choicesChanged follows the checkbox and the port", () => {
  assert.deepEqual(choicesChanged(undefined, { overlay: false }), { overlay: false, portChanged: false });
  assert.deepEqual(choicesChanged({ overlay: false }, { overlay: true }), { overlay: true, portChanged: false });
  assert.deepEqual(choicesChanged({ port: 47813 }, { port: 5000 }), { overlay: true, portChanged: true });
  assert.deepEqual(choicesChanged({ port: 5000 }, undefined), { overlay: true, portChanged: true });
  assert.deepEqual(choicesChanged({ port: 5000, overlay: false }, { port: "5000", overlay: false }), {
    overlay: false,
    portChanged: false,
  });
});

test("a watch page asks once and does not poll without pending", async () => {
  const run = harness({ replies: [answer()] });
  run.follower.follow(ID);
  await flush();
  assert.deepEqual(run.asks, [ID]);
  assert.equal(run.follower.videoId, ID);
  assert.deepEqual(run.follower.cues, LINES);
  assert.equal(run.timers.size, 0);
  assert.ok(run.rendered > 0);
});

test("pending asks again every 2 seconds until it is not", async () => {
  const run = harness({
    replies: [
      answer({ pending: true, cues: [] }),
      answer({ pending: true, cues: LINES.slice(0, 1) }),
      answer({ complete: true }),
    ],
  });
  run.follower.follow(ID);
  await flush();
  assert.deepEqual(run.follower.cues, []);
  assert.deepEqual([...run.timers.values()].map((timer) => timer.ms), [POLL_MS]);
  await run.fire();
  assert.deepEqual(run.follower.cues, LINES.slice(0, 1));
  assert.equal(run.timers.size, 1);
  await run.fire();
  assert.deepEqual(run.follower.cues, LINES);
  assert.equal(run.timers.size, 0);
  assert.deepEqual(run.asks, [ID, ID, ID]);
});

test("a whole translation is kept; one that is half done shows but is not kept", async () => {
  const run = harness({ replies: [answer({ pending: true }), answer({ complete: true, language: "tr" })] });
  run.follower.follow(ID);
  await flush();
  assert.deepEqual(run.follower.cues, LINES);
  assert.deepEqual(run.remembered, []);
  await run.fire();
  assert.deepEqual(run.remembered, [{ videoId: ID, language: "tr", cues: LINES }]);
});

test("a whole translation answered again while another job is pending is kept once", async () => {
  const whole = answer({ complete: true, pending: true, language: "tr" });
  const run = harness({ replies: [whole, whole, whole, whole, whole] });
  run.follower.follow(ID);
  await flush();
  for (let poll = 1; poll < 5; poll += 1) {
    await run.fire();
  }
  assert.equal(run.asks.length, 5);
  assert.deepEqual(run.remembered, [{ videoId: ID, language: "tr", cues: LINES }]);
});

test("another whole translation of the video is kept again, and so is the same one after another video", async () => {
  const turkish = answer({ complete: true, language: "tr" });
  const french = answer({ complete: true, language: "fr", job_id: "f00d" });
  const run = harness({
    replies: [turkish, french, answer({ video_id: OTHER, complete: true }), turkish],
  });
  run.follower.follow(ID);
  await flush();
  run.follower.refresh();
  await flush();
  run.follower.follow(OTHER);
  await flush();
  run.follower.follow(ID);
  await flush();
  assert.deepEqual(
    run.remembered.map((kept) => [kept.videoId, kept.language]),
    [
      [ID, "tr"],
      [ID, "fr"],
      [OTHER, "en"],
      [ID, "tr"],
    ],
  );
});

test("a translation that could not be kept is kept at the next answer", async () => {
  const whole = answer({ complete: true });
  let refusals = 1;
  const remembered = [];
  const follower = createFollower({
    ask: async () => whole,
    recall: async () => null,
    async remember(videoId) {
      if (refusals > 0) {
        refusals -= 1;
        throw new Error("QUOTA_BYTES quota exceeded");
      }
      remembered.push(videoId);
    },
    render() {},
    setTimer: () => 1,
    clearTimer() {},
  });
  follower.follow(ID);
  await flush();
  assert.deepEqual(remembered, []);
  follower.refresh();
  await flush();
  assert.deepEqual(remembered, [ID]);
});

test("the kept translation shows when the server has none or does not answer", async () => {
  const run = harness({ replies: [FAILED, NONE], kept: { [ID]: KEPT } });
  run.follower.follow(ID);
  await flush();
  assert.deepEqual(run.recalled, [ID]);
  assert.deepEqual(run.follower.cues, KEPT);
  run.follower.refresh();
  await flush();
  assert.deepEqual(run.follower.cues, KEPT);
  assert.equal(run.timers.size, 0);
});

test("an answer with lines replaces the kept translation, and the kept one comes back when they go", async () => {
  const run = harness({ replies: [answer(), NONE], kept: { [ID]: KEPT } });
  run.follower.follow(ID);
  await flush();
  assert.deepEqual(run.follower.cues, LINES);
  run.follower.refresh();
  await flush();
  assert.deepEqual(run.follower.cues, KEPT);
});

test("an older server without the route is no subtitles", async () => {
  const run = harness({ replies: [{ ok: true, subtitles: null }] });
  run.follower.follow(ID);
  await flush();
  assert.deepEqual(run.follower.cues, []);
  assert.equal(run.timers.size, 0);
});

test("lines that are not cues are left out, and an answer for another video is ignored", async () => {
  const messy = answer({ cues: [{ start: 2, end: 1, text: "bad" }, ...LINES, { text: "no time" }] });
  const run = harness({ replies: [messy, answer({ video_id: OTHER, cues: KEPT })] });
  run.follower.follow(ID);
  await flush();
  assert.deepEqual(run.follower.cues, LINES);
  run.follower.refresh();
  await flush();
  assert.deepEqual(run.follower.cues, LINES);
});

test("another video clears the lines and the old answer is dropped", async () => {
  const first = deferred();
  const run = harness({ replies: [() => first.promise, answer({ video_id: OTHER, cues: KEPT })] });
  run.follower.follow(ID);
  await flush();
  run.follower.follow(OTHER);
  assert.equal(run.follower.videoId, OTHER);
  assert.deepEqual(run.follower.cues, []);
  first.resolve(answer({ pending: true }));
  await flush();
  assert.deepEqual(run.asks, [ID, OTHER]);
  assert.deepEqual(run.follower.cues, KEPT);
  assert.equal(run.timers.size, 0);
});

test("a page that is not a watch page asks nothing and stops polling", async () => {
  const run = harness({ replies: [answer({ pending: true })] });
  run.follower.follow(ID);
  await flush();
  assert.equal(run.timers.size, 1);
  run.follower.follow(null);
  await flush();
  assert.equal(run.timers.size, 0);
  assert.equal(run.follower.videoId, null);
  assert.deepEqual(run.follower.cues, []);
  run.follower.refresh();
  await flush();
  assert.deepEqual(run.asks, [ID]);
});

test("following the same video again asks again, as after a navigation or a refresh", async () => {
  const run = harness({ replies: [answer(), answer(), answer()] });
  run.follower.follow(ID);
  await flush();
  run.follower.follow(ID);
  await flush();
  run.follower.refresh();
  await flush();
  assert.deepEqual(run.asks, [ID, ID, ID]);
  assert.deepEqual(run.recalled, [ID]);
});

test("asks made while one is out are folded into one more", async () => {
  const first = deferred();
  const run = harness({ replies: [() => first.promise, answer()] });
  run.follower.follow(ID);
  await flush();
  run.follower.refresh();
  run.follower.refresh();
  first.resolve(NONE);
  await flush();
  assert.deepEqual(run.asks, [ID, ID]);
  assert.deepEqual(run.follower.cues, LINES);
});

test("failures while pending ask again, up to a limit", async () => {
  const run = harness({ replies: [answer({ pending: true })] });
  run.follower.follow(ID);
  await flush();
  for (let failure = 1; failure < MAX_FAILURES; failure += 1) {
    assert.equal(run.timers.size, 1, `after ${failure - 1} failures`);
    await run.fire();
  }
  assert.equal(run.timers.size, 1);
  await run.fire();
  assert.equal(run.timers.size, 0);
  assert.equal(run.asks.length, 1 + MAX_FAILURES);
  assert.deepEqual(run.follower.cues, LINES);
});

test("an ask that throws counts as a failure", async () => {
  const run = harness({
    replies: [
      () => {
        throw new Error("Extension context invalidated.");
      },
    ],
    kept: { [ID]: KEPT },
  });
  run.follower.follow(ID);
  await flush();
  assert.deepEqual(run.follower.cues, KEPT);
});

test("stop ends the polling and asks nothing more", async () => {
  const run = harness({ replies: [answer({ pending: true })] });
  run.follower.follow(ID);
  await flush();
  run.follower.stop();
  assert.equal(run.timers.size, 0);
  run.follower.follow(OTHER);
  run.follower.refresh();
  await flush();
  assert.deepEqual(run.asks, [ID]);
});
