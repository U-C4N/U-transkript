import assert from "node:assert/strict";
import { test } from "node:test";

import { iconPaths } from "../lib/icons.js";

test("the lit icons while connected", () => {
  assert.deepEqual(iconPaths(true), {
    16: "icons/on-16.png",
    32: "icons/on-32.png",
    48: "icons/on-48.png",
    128: "icons/on-128.png",
  });
});

test("the grey icons while not connected", () => {
  assert.deepEqual(iconPaths(false), {
    16: "icons/off-16.png",
    32: "icons/off-32.png",
    48: "icons/off-48.png",
    128: "icons/off-128.png",
  });
});
