import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { Script } from "node:vm";

const EXTENSION = join(dirname(fileURLToPath(import.meta.url)), "..");

// The modules: the panel, the service worker and lib/.
const FILES = [
  "popup.js",
  "background.js",
  ...readdirSync(join(EXTENSION, "lib"))
    .filter((name) => name.endsWith(".js"))
    .map((name) => `lib/${name}`),
];

// Content scripts that the manifest declares run as classic scripts, not as modules.
const CLASSIC = ["content.js"];

for (const file of FILES) {
  test(`node --check passes for ${file}`, () => {
    const result = spawnSync(process.execPath, ["--check", join(EXTENSION, file)], {
      encoding: "utf8",
    });
    assert.equal(result.status, 0, result.stderr);
  });
}

for (const file of CLASSIC) {
  test(`${file} parses as a classic script`, () => {
    const source = readFileSync(join(EXTENSION, file), "utf8");
    // Throws a SyntaxError for a static import or export, or a top-level await.
    assert.doesNotThrow(() => new Script(source, { filename: file }));
  });
}

test("every module of lib is checked", () => {
  assert.ok(FILES.length >= 7);
  for (const name of ["bridge", "choices", "cues", "icons", "video", "view"]) {
    assert.ok(FILES.includes(`lib/${name}.js`), name);
  }
});

test("a static import is refused as a classic script", () => {
  assert.throws(() => new Script('import { x } from "./lib/x.js";'), SyntaxError);
  assert.throws(() => new Script("await 1;"), SyntaxError);
  assert.doesNotThrow(() => new Script('(async () => { await import("./lib/x.js"); })();'));
});
