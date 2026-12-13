#!/usr/bin/env node
/**
 * Workbench style contract: host tokens only, host page grammar, no private
 * design system.
 *
 * Run: node tests/workbench_tokens.spec.js
 * CI:  the Decision Studio plugin job runs it with the plugin contract.
 *
 * The page used to carry a `--wb-*` token block measured from Automation tasks
 * plus a primitives module that restated every control's height and type. That
 * parallel system is gone: the Workbench page speaks the host's own tokens and
 * the measured values host pages state literally. This file keeps it that way.
 */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const ROOT = path.join(__dirname, "..");
const SRC = path.join(ROOT, "examples", "dsh", "packages", "clawock-dsh", "src");
const WORKBENCH = path.join(SRC, "workbench");
const css = fs.readFileSync(path.join(WORKBENCH, "workbench.module.css"), "utf8");
const moduleFiles = fs.readdirSync(WORKBENCH).filter((file) => file.endsWith(".ts"));

test("the page owns no token layer of its own", () => {
  assert.doesNotMatch(css, /--wb-[a-z0-9-]+\s*:/, "no plugin-owned token block");
  assert.doesNotMatch(css, /--(?:fs|lh)-[a-z0-9]+\s*:/, "no private type ladder for this page");
  // The one sheet keeps using the host's surfaces, text and border ladder.
  for (const token of ["--dsw-alias-bg-base", "--dsw-alias-label-primary", "--dsw-alias-label-tertiary", "--dsw-alias-border-l4"]) {
    assert.ok(css.includes(`var(${token}`), `the sheet uses the host token ${token}`);
  }
});

test("colours are host tokens; literal colours survive only as var() fallbacks", () => {
  const hex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((match) => ({
    value: match[0], at: match.index,
  }));
  for (const hit of hex) {
    const before = css.slice(Math.max(0, hit.at - 80), hit.at);
    assert.match(before, /var\(--dsw-[a-z0-9-]+,\s*$/,
      `a literal colour must be the fallback of a host token: ${hit.value}`);
  }
  assert.doesNotMatch(css, /rgba?\((?!\s*8, 12, 20)[^)]*\)\s*;/, "no invented colour beds");
});

test("the page keeps the measured host page grammar", () => {
  const has = (re, why) => assert.match(css, re, why);
  has(/\.pageContent\s*\{[^}]*max-width:\s*calc\(960px/, "960px content column");
  has(/\.pageTitle\s*\{[^}]*font-size:\s*20px[^}]*line-height:\s*28px[^}]*font-weight:\s*500/, "20/28/500 page title");
  has(/\.row\s*\{[^}]*min-height:\s*62px[^}]*padding:\s*8px[^}]*border-radius:\s*12px/, "62px host row, 8px inset");
  has(/\.rowTitle\s*\{[^}]*font-size:\s*14px[^}]*line-height:\s*23px[^}]*font-weight:\s*500/, "14/23/500 row title");
  has(/\.rowSub\s*\{[^}]*font-size:\s*13px[^}]*line-height:\s*21px/, "13/21 row meta");
  has(/\.filterTab\s*\{[^}]*height:\s*28px[^}]*border-radius:\s*14px/, "28px host filter tab");
  has(/\.detailTabsBar\s*\{[^}]*height:\s*44px/, "44px detail tab strip");
  has(/\.detailTitle\s*\{[^}]*font-size:\s*16px[^}]*line-height:\s*24px/, "16/24 detail title");
  has(/\.btnMd\s*\{[^}]*height:\s*32px/, "32px page control");
  has(/\.btnLg\s*\{[^}]*height:\s*36px/, "36px section control");
  has(/\.btnSm\s*\{[^}]*height:\s*28px/, "28px field control");
});

test("one page module, one detail module, no resurrected primitive monolith", () => {
  for (const file of ["page.ts", "detail.ts", "providers.ts", "overview.ts", "icon.ts", "shared.ts", "data.ts", "primitives.ts", "base.ts"]) {
    assert.ok(moduleFiles.includes(file), `the Workbench is split into ${file}`);
  }
  assert.ok(!fs.existsSync(path.join(SRC, "workbench-primitives.ts")),
    "the old primitives file is gone; its controls live in workbench/primitives.ts");
  for (const file of moduleFiles) {
    const text = fs.readFileSync(path.join(WORKBENCH, file), "utf8");
    assert.doesNotMatch(text, /from '\.\.\/workbench-primitives\.ts'/, `${file} imports the removed module`);
    assert.doesNotMatch(text, /@deepseek-ai\/dsh-client-ui-primitives/, `${file} imports a Harness client package`);
  }
});

test("the sidebar alert is the host's trailing seat, not a rewritten label", () => {
  const icon = fs.readFileSync(path.join(WORKBENCH, "icon.ts"), "utf8");
  assert.match(icon, /sidebar\.panellist\.trailing|WorkbenchTrailing/, "the alert has its own trailing component");
  assert.doesNotMatch(icon, /setAttribute\(|textContent\s*=|querySelector\(/, "the icon never rewrites the host row");
  const client = fs.readFileSync(path.join(SRC, "client.ts"), "utf8");
  assert.match(client, /sidebar\.panellist\.trailing/, "the entry registers the trailing seat");
  assert.doesNotMatch(client, /data-wb-rail|wb-badge/, "the old badge/rail hacks are gone");
});
