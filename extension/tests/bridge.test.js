import assert from "node:assert/strict";
import { test } from "node:test";

import { BridgeError, createBridge, DEFAULT_PORT, mayPass, PROTOCOL } from "../lib/bridge.js";

const STATUS = { name: "utmax", version: "0.3.0", protocol: 1, jobs: [] };
const GET_HEADERS = { "X-Utmax-Extension": "1" };
const POST_HEADERS = { "X-Utmax-Extension": "1", "Content-Type": "application/json" };

function json(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
}

/** A fake fetch that records its calls and answers with `answer(url, init)`. */
function fakeFetch(answer) {
  const calls = [];
  const fetch = async (url, init) => {
    calls.push({ url, method: init.method, headers: init.headers, body: init.body });
    return answer(url, init);
  };
  return { fetch, calls };
}

test("the constants match the server", () => {
  assert.equal(DEFAULT_PORT, 47813);
  assert.equal(PROTOCOL, 1);
});

test("status asks GET /v1/status with the extension's header", async () => {
  const { fetch, calls } = fakeFetch(() => json(STATUS));
  const link = await createBridge({ fetch }).status();
  assert.deepEqual(link, { connected: true, status: STATUS });
  assert.deepEqual(calls, [
    {
      url: "http://127.0.0.1:47813/v1/status",
      method: "GET",
      headers: GET_HEADERS,
      body: undefined,
    },
  ]);
});

test("video asks GET /v1/videos/{id}", async () => {
  const answer = { video: { video_id: "dQw4w9WgXcQ", title: "T" }, tracks: [] };
  const { fetch, calls } = fakeFetch(() => json(answer));
  assert.deepEqual(await createBridge({ fetch }).video("dQw4w9WgXcQ"), answer);
  assert.deepEqual(calls, [
    {
      url: "http://127.0.0.1:47813/v1/videos/dQw4w9WgXcQ",
      method: "GET",
      headers: GET_HEADERS,
      body: undefined,
    },
  ]);
});

test("addJob posts the body as JSON to /v1/jobs", async () => {
  const job = { id: "j1", state: "queued" };
  const body = { video: "dQw4w9WgXcQ", output: "mp4", subtitles: "original" };
  const { fetch, calls } = fakeFetch(() => json(job, 201));
  assert.deepEqual(await createBridge({ fetch }).addJob(body), job);
  assert.deepEqual(calls, [
    {
      url: "http://127.0.0.1:47813/v1/jobs",
      method: "POST",
      headers: POST_HEADERS,
      body: JSON.stringify(body),
    },
  ]);
});

test("cancelJob posts to /v1/jobs/{id}/cancel", async () => {
  const job = { id: "j1", state: "cancelled" };
  const { fetch, calls } = fakeFetch(() => json(job));
  assert.deepEqual(await createBridge({ fetch }).cancelJob("j1"), job);
  assert.deepEqual(calls, [
    {
      url: "http://127.0.0.1:47813/v1/jobs/j1/cancel",
      method: "POST",
      headers: POST_HEADERS,
      body: "{}",
    },
  ]);
});

test("a custom port", async () => {
  const { fetch, calls } = fakeFetch(() => json(STATUS));
  await createBridge({ port: 5000, fetch }).status();
  assert.equal(calls[0].url, "http://127.0.0.1:5000/v1/status");
});

test("status reports not connected for anything that is not utmax", async () => {
  const answers = [
    () => Promise.reject(new TypeError("Failed to fetch")),
    () => json({ error: { message: "boom", suggestion: null } }, 500),
    () => new Response("<html>hello</html>", { status: 200 }),
    () => json({ name: "other", protocol: 1 }),
    () => json(["utmax"]),
    () => json(null),
  ];
  for (const answer of answers) {
    const { fetch } = fakeFetch(answer);
    assert.deepEqual(await createBridge({ fetch }).status(), { connected: false, status: null });
  }
});

test("status gives up after the timeout", async () => {
  const fetch = (url, init) =>
    new Promise((resolve, reject) => {
      init.signal.addEventListener("abort", () => reject(init.signal.reason));
    });
  const link = await createBridge({ fetch, timeoutMs: 10 }).status();
  assert.deepEqual(link, { connected: false, status: null });
});

test("an error body becomes a BridgeError with message, suggestion and status", async () => {
  const error = { message: "Video unavailable.", suggestion: "Check the link." };
  const { fetch } = fakeFetch(() => json({ error }, 502));
  await assert.rejects(createBridge({ fetch }).video("dQw4w9WgXcQ"), (thrown) => {
    assert.ok(thrown instanceof BridgeError);
    assert.ok(thrown instanceof Error);
    assert.equal(thrown.message, "Video unavailable.");
    assert.equal(thrown.suggestion, "Check the link.");
    assert.equal(thrown.status, 502);
    return true;
  });
});

test("a failure without an error body is still a BridgeError", async () => {
  const { fetch } = fakeFetch(() => new Response("nope", { status: 500 }));
  await assert.rejects(createBridge({ fetch }).addJob({}), (thrown) => {
    assert.ok(thrown instanceof BridgeError);
    assert.equal(thrown.status, 500);
    return true;
  });
  const offline = fakeFetch(() => Promise.reject(new TypeError("Failed to fetch")));
  await assert.rejects(createBridge({ fetch: offline.fetch }).cancelJob("j1"), (thrown) => {
    assert.ok(thrown instanceof BridgeError);
    assert.equal(thrown.status, 0);
    return true;
  });
});

test("only a missing answer or a server failure may pass by itself", () => {
  assert.equal(mayPass(new BridgeError("no answer")), true);
  assert.equal(mayPass(new BridgeError("YouTube failed", { status: 502 })), true);
  assert.equal(mayPass(new BridgeError("failed", { status: 500 })), true);
  assert.equal(mayPass(new BridgeError("bad id", { status: 400 })), false);
  assert.equal(mayPass(new BridgeError("no route", { status: 404 })), false);
  assert.equal(mayPass(new BridgeError("refused", { status: 403 })), false);
  assert.equal(mayPass(null), false);
});

test("subtitles asks GET /v1/videos/{id}/subtitles", async () => {
  const answer = {
    video_id: "aqz-KE-bpKQ",
    job_id: "c585",
    language: "en",
    complete: false,
    pending: true,
    cues: [{ start: 0.079, end: 2.559, text: "Hello, and welcome back." }],
  };
  const { fetch, calls } = fakeFetch(() => json(answer));
  assert.deepEqual(await createBridge({ fetch }).subtitles("aqz-KE-bpKQ"), answer);
  assert.deepEqual(calls, [
    {
      url: "http://127.0.0.1:47813/v1/videos/aqz-KE-bpKQ/subtitles",
      method: "GET",
      headers: GET_HEADERS,
      body: undefined,
    },
  ]);
});

test("subtitles of an older server without the route is null", async () => {
  const withBody = fakeFetch(() => json({ error: { message: "Not found.", suggestion: null } }, 404));
  assert.equal(await createBridge({ fetch: withBody.fetch }).subtitles("aqz-KE-bpKQ"), null);
  const bare = fakeFetch(() => new Response("nope", { status: 404 }));
  assert.equal(await createBridge({ fetch: bare.fetch }).subtitles("aqz-KE-bpKQ"), null);
});

test("a failure of subtitles is a BridgeError", async () => {
  const error = { message: "Not a valid video ID.", suggestion: "Check the link." };
  const refused = fakeFetch(() => json({ error }, 400));
  await assert.rejects(createBridge({ fetch: refused.fetch }).subtitles("bad"), (thrown) => {
    assert.ok(thrown instanceof BridgeError);
    assert.equal(thrown.status, 400);
    return true;
  });
  const offline = fakeFetch(() => Promise.reject(new TypeError("Failed to fetch")));
  await assert.rejects(createBridge({ fetch: offline.fetch }).subtitles("aqz-KE-bpKQ"), (thrown) => {
    assert.ok(thrown instanceof BridgeError);
    assert.equal(thrown.status, 0);
    return true;
  });
});

test("translations asks GET /v1/videos/{id}/translations", async () => {
  const answer = {
    video_id: "M7lc1UVf-VE",
    showing: "tr",
    translations: [
      { language: "tr", path: "C:\\Users\\me\\Downloads\\utmax\\translations\\Title [M7lc1UVf-VE].tr.srt" },
    ],
  };
  const { fetch, calls } = fakeFetch(() => json(answer));
  assert.deepEqual(await createBridge({ fetch }).translations("M7lc1UVf-VE"), answer);
  assert.deepEqual(calls, [
    {
      url: "http://127.0.0.1:47813/v1/videos/M7lc1UVf-VE/translations",
      method: "GET",
      headers: GET_HEADERS,
      body: undefined,
    },
  ]);
});

test("translations of an older server without the route is null", async () => {
  const withBody = fakeFetch(() => json({ error: { message: "Not found.", suggestion: null } }, 404));
  assert.equal(await createBridge({ fetch: withBody.fetch }).translations("M7lc1UVf-VE"), null);
  const bare = fakeFetch(() => new Response("nope", { status: 404 }));
  assert.equal(await createBridge({ fetch: bare.fetch }).translations("M7lc1UVf-VE"), null);
});

test("a failure of translations is a BridgeError", async () => {
  const error = { message: "Not a valid video ID.", suggestion: "Check the link." };
  const refused = fakeFetch(() => json({ error }, 400));
  await assert.rejects(createBridge({ fetch: refused.fetch }).translations("bad"), (thrown) => {
    assert.ok(thrown instanceof BridgeError);
    assert.equal(thrown.status, 400);
    assert.equal(thrown.message, "Not a valid video ID.");
    return true;
  });
  const offline = fakeFetch(() => Promise.reject(new TypeError("Failed to fetch")));
  await assert.rejects(createBridge({ fetch: offline.fetch }).translations("M7lc1UVf-VE"), (thrown) => {
    assert.ok(thrown instanceof BridgeError);
    assert.equal(thrown.status, 0);
    return true;
  });
});
