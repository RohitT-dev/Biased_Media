import assert from "node:assert/strict";
import { test } from "node:test";

import { stanceLabel } from "./domain.ts";
import { formatINR, formatIndianNumber, formatLakhCrore, formatMetric } from "./format.ts";

test("indian digit grouping", () => {
  assert.equal(formatIndianNumber(1234567), "12,34,567");
});

test("lakh / crore", () => {
  assert.equal(formatLakhCrore(12_500_000), "1.25 crore");
  assert.equal(formatLakhCrore(450_000), "4.5 lakh");
  assert.equal(formatLakhCrore(450_000, "hi"), "4.5 लाख");
  assert.equal(formatINR(2_00_00_000), "₹2 crore");
});

test("metric units", () => {
  assert.equal(formatMetric(81.234, "%"), "81.2%");
});

test("stance labels are clamped", () => {
  assert.equal(stanceLabel(0), "Neutral");
  assert.equal(stanceLabel(5), "Very favourable");
  assert.equal(stanceLabel(-2, "hi"), "बहुत आलोचनात्मक");
});
