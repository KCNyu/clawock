#!/usr/bin/env node
/**
 * Workbench type contract: the host's measured page type, no private ladder.
 *
 * Run: node tests/workbench_typography.spec.js
 *
 * The page states the host's page type literally (as Automation tasks does in
 * its own module) from a closed set of whole-pixel steps; state and theme
 * selectors may change colour but never size. The Decision Mind sheet keeps
 * its separate ladder and its own contract in the plugin spec.
 */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const ROOT = path.join(__dirname, "..");
const WORKBENCH = path.join(ROOT, "examples", "dsh", "packages", "clawock-dsh", "src", "workbench");
const css = fs.readFileSync(path.join(WORKBENCH, "workbench.module.css"), "utf8");
const files = fs.readdirSync(WORKBENCH).filter((file) => file.endsWith(".ts"));

/** The closed page-type set: the host's measured steps. */
const SIZES = new Set([11, 12, 13, 14, 16, 20]);
const LINES = new Set([16, 18, 20, 21, 22, 23, 24, 28]);

test("every font size and line height is one of the host's measured steps", () => {
  const sizes = [...css.matchAll(/font-size:\s*(\d+(?:\.\d+)?)px/g)].map((match) => Number(match[1]));
  const lines = [...css.matchAll(/line-height:\s*(\d+(?:\.\d+)?)px/g)].map((match) => Number(match[1]));
  assert.ok(sizes.length > 10, "the page states its type");
  for (const value of sizes) assert.ok(SIZES.has(value), "undocumented font size: " + value + "px");
  for (const value of lines) assert.ok(LINES.has(value), "undocumented line height: " + value + "px");
  assert.equal(new Set(sizes).size <= SIZES.size, true);
});

test("state and theme selectors never change the type size", () => {
  const bad = [];
  const rule = /([^{}]+)\{([^{}]*)\}/g;
  for (const match of css.matchAll(rule)) {
    const selector = match[1];
    if (!/data-wb-|data-ds-dark-theme|:hover|:disabled|\[disabled\]|prefers-reduced-motion/.test(selector)) continue;
    if (/(?:^|;)\s*(?:font-size|line-height)\s*:/.test(match[2])) bad.push(selector.trim());
  }
  assert.deepEqual(bad, [], "state selectors change type: " + bad.join(" | "));
});

test("the page uses the host's font families and no inline type styles", () => {
  assert.match(css, /var\(--dsw-font-family/, "host UI family");
  assert.match(css, /var\(--ds-font-family-code/, "host code family");
  for (const file of files) {
    const text = fs.readFileSync(path.join(WORKBENCH, file), "utf8");
    assert.doesNotMatch(text, /\b(fontSize|lineHeight|letterSpacing|fontWeight)\s*:/,
      file + " sets type inline");
    assert.doesNotMatch(text, /(?:font-size|line-height|letter-spacing)\s*:\s*['"`]?\d/,
      file + " embeds a raw type declaration");
  }
});
