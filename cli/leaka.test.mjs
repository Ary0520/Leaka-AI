import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { browserArgs, describe, pickEngine } from "./engines.mjs";
import { options } from "./leaka.mjs";
import { handle } from "./mcp.mjs";
import { checkPrompt, huntPrompt } from "./prompts.mjs";
import { html, markdown } from "./report.mjs";

const bug = { title: "Total <b>wrong</b>", severity: "high", steps: ["Open @admin", "Click"], expected: "$90", actual: "$110", screenshot: "bug-1.png" };
const report = (over) => ({ url: "http://x/", date: "today", verified: true, bugs: [bug], covered: [], unsure: [], dropped: [], ...over });

test("local addresses default to http, others to https", () => {
  assert.equal(options(["localhost:3000"], {}).url, "http://localhost:3000/");
  assert.equal(options(["staging.example.com"], {}).url, "https://staging.example.com/");
  assert.equal(options([], {}), null);
});

test("bad options are refused", () => {
  assert.throws(() => options(["localhost", "--steps", "0"], {}));
  assert.throws(() => options(["localhost", "--login", "nopassword"], {}));
});

test("Claude Code is the default, then whichever API key is set", () => {
  const key = { OPENROUTER_API_KEY: "k" };
  assert.equal(pickEngine({}, key, () => true).name, "claude");
  assert.equal(pickEngine({}, key, () => false).provider, "openrouter");
  assert.equal(pickEngine({}, key, () => false).headers["HTTP-Referer"], "https://www.leaka.live");
  assert.equal(pickEngine({ engine: "openrouter" }, key, () => true).provider, "openrouter");
  assert.throws(() => pickEngine({ engine: "openai" }, key, () => true), /OPENAI_API_KEY/);
  assert.throws(() => pickEngine({}, {}, () => false), /Claude Code/);
});

test("the password never reaches a prompt or the browser's command line", () => {
  const o = { ...options(["localhost", "--login", "me@x.test:hunter2"], {}), secrets: "/tmp/s.env" };
  const seen = [huntPrompt(o), checkPrompt(o, bug, 1), ...browserArgs(o)].join(" ");
  assert.ok(seen.includes("LEAKA_PASSWORD"));
  assert.ok(!seen.includes("hunter2") && !seen.includes("me@x.test"));
});

test("a replay is told how to sign in to the account the first run created", () => {
  const o = options(["localhost"], {});
  assert.ok(checkPrompt(o, bug, 1, "tester / made-up-pass").includes("made-up-pass"));
  assert.ok(!checkPrompt(o, bug, 1).includes("already created an account"));
});

test("reports escape what came from the page", () => {
  assert.ok(!html(report(), "/nowhere").includes("<b>wrong"));
  const md = markdown(report());
  assert.ok(!md.includes("<b>wrong"));
  assert.ok(!md.includes("@admin"), "must not ping people from a pull request comment");
});

test("a screenshot name can't reach outside the report folder", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "leaka-test-"));
  fs.mkdirSync(path.join(dir, "out"));
  fs.writeFileSync(path.join(dir, "secret.png"), "secret");
  const page = html(report({ bugs: [{ ...bug, screenshot: "../secret.png" }] }), path.join(dir, "out"));
  fs.rmSync(dir, { recursive: true });
  assert.ok(!page.includes("<img"));
});

test("no bugs reads as no bugs", () => {
  assert.match(markdown(report({ bugs: [], covered: ["sign in"] })), /^### No bugs found/);
});

test("the MCP server lists its tools and reports bad calls as errors", async () => {
  assert.deepEqual(handle({ method: "tools/list" }).tools.map((t) => t.name), ["test_app", "get_report"]);
  assert.equal((await handle({ method: "tools/call", params: { name: "get_report", arguments: { id: "nope" } } })).isError, true);
  assert.equal((await handle({ method: "tools/call", params: { name: "test_app", arguments: { url: "--out=/etc" } } })).isError, true);
  assert.throws(() => handle({ method: "nope" }));
});

test("steps are described in plain words", () => {
  assert.equal(describe("mcp__browser__browser_click", { element: "Save" }), "click Save");
  assert.equal(describe("browser_snapshot", {}), null);
});
