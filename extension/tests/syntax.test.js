import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const EXTENSION = join(dirname(fileURLToPath(import.meta.url)), "..");

const FILES = [
  "popup.js",
  "background.js",
  ...readdirSync(join(EXTENSION, "lib"))
    .filter((name) => name.endsWith(".js"))
    .map((name) => `lib/${name}`),
];

for (const file of FILES) {
  test(`node --check passes for ${file}`, () => {
    const result = spawnSync(process.execPath, ["--check", join(EXTENSION, file)], {
      encoding: "utf8",
    });
    assert.equal(result.status, 0, result.stderr);
  });
}

test("every module of lib is checked", () => {
  assert.ok(FILES.length >= 7);
  for (const name of ["bridge", "choices", "icons", "video", "view"]) {
    assert.ok(FILES.includes(`lib/${name}.js`), name);
  }
});
