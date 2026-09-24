import assert from "node:assert/strict";
import { test } from "node:test";

import { corsOrigin, parseTileJsonPath, parseTilePath, resolveArchive } from "./routes.ts";

test("tile paths", () => {
  assert.deepEqual(parseTilePath("/up/7/92/54.mvt"), { name: "up", z: 7, x: 92, y: 54, ext: "mvt" });
  assert.equal(parseTilePath("/up/7/200/54.mvt"), null); // x out of range for z7
  assert.equal(parseTilePath("/../secret/1/0/0.mvt"), null);
  assert.equal(parseTileJsonPath("/up.json"), "up");
});

test("cors", () => {
  assert.equal(corsOrigin("https://a.org", "https://a.org,https://b.org"), "https://a.org");
  assert.equal(corsOrigin("https://evil.org", "https://a.org"), null);
  assert.equal(corsOrigin("https://x.org", "*"), "*");
  assert.equal(corsOrigin(null, "*"), null);
});

test("aliases", () => {
  assert.equal(resolveArchive("up", { up: "up-202609241200.pmtiles" }), "up-202609241200.pmtiles");
  assert.equal(resolveArchive("up", {}), "up.pmtiles");
});
