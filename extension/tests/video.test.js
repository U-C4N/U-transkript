import assert from "node:assert/strict";
import { test } from "node:test";

import { videoIdFromUrl } from "../lib/video.js";

const ID = "dQw4w9WgXcQ";

test("video links give the video id", () => {
  const links = [
    `https://www.youtube.com/watch?v=${ID}`,
    `https://www.youtube.com/watch?v=${ID}&list=PL123&t=30s`,
    `https://www.youtube.com/watch?feature=share&v=${ID}`,
    `https://m.youtube.com/watch?v=${ID}`,
    `https://music.youtube.com/watch?v=${ID}`,
    `https://youtube.com/watch?v=${ID}`,
    `https://youtu.be/${ID}?si=abc`,
    `https://www.youtube.com/shorts/${ID}`,
    `https://www.youtube.com/live/${ID}`,
    `https://www.youtube.com/embed/${ID}`,
    `https://www.youtube-nocookie.com/embed/${ID}`,
  ];
  for (const link of links) {
    assert.equal(videoIdFromUrl(link), ID, link);
  }
});

test("pages that are not a video give null", () => {
  const pages = [
    "https://www.youtube.com/",
    "https://www.youtube.com/results?search_query=x",
    "https://www.youtube.com/@RickAstleyYT",
    "https://www.youtube.com/playlist?list=PL123",
    "https://www.youtube.com/watch?v=short",
    `https://example.com/watch?v=${ID}`,
    `https://notyoutube.com/watch?v=${ID}`,
    "chrome://extensions",
    "not a url",
    "",
    undefined,
    null,
  ];
  for (const page of pages) {
    assert.equal(videoIdFromUrl(page), null, String(page));
  }
});
