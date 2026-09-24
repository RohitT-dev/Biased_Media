import assert from "node:assert/strict";
import { test } from "node:test";

import { buildLegend, choroplethColor, quantileBreaks, rampFor, tileUrl } from "./index.ts";

test("quantile breaks", () => {
  assert.deepEqual(quantileBreaks([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]), [3, 5, 7, 9]);
  assert.deepEqual(quantileBreaks([]), []);
});

test("ramp flips when lower is better", () => {
  const up = rampFor(true);
  const down = rampFor(false);
  assert.equal(up[0], down[down.length - 1]);
});

test("choropleth expression has a no-data branch", () => {
  const e = choroplethColor([10, 20], ["a", "b", "c"]);
  assert.equal(e[0], "case");
  assert.equal(e[e.length - 1], "#e6e2d8");
});

test("legend has breaks+1 items", () => {
  assert.equal(buildLegend([10, 20, 30], ["a", "b", "c", "d"], String).length, 4);
});

test("tile url", () => {
  assert.equal(tileUrl("https://tiles.x/", "UP"), "https://tiles.x/up/{z}/{x}/{y}.mvt");
});
