#!/usr/bin/env node
// npx leaka http://localhost:3000
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { parseArgs } from "node:util";
import { pathToFileURL } from "node:url";
import { ensureBrowser, pickEngine, run } from "./engines.mjs";
import { CHECK_SCHEMA, HUNT_SCHEMA, checkPrompt, huntPrompt } from "./prompts.mjs";
import { headline, html, markdown } from "./report.mjs";

const HELP = `
  leaka <url>                         use the app like a person and report the bugs
  leaka mcp                           run as an MCP server, for Cursor, Codex and others

  --focus "checkout and refunds"      what to test (default: whatever matters most)
  --login user:password               a test account (or set LEAKA_LOGIN)
  --storage-state file.json           start signed in, from a Playwright storage state
  --steps 60                          how long to look, in browser actions
  --engine claude|openrouter|anthropic|openai    default: Claude Code if installed
  --model name                        a specific model
  --out leaka-report                  where the report goes
  --show                              watch the browser while it works
  --no-verify                         skip reproducing each bug a second time
  --fail-on-bugs                      exit with code 1 if bugs are found (for CI)

  Only test apps you own or may test. Use staging and a test account, not production.
`;

const SCRATCH = /^(page|console|network)-.*\.(yml|log|txt)$/;
const tty = process.stdout.isTTY;
const c = (n) => (s) => (tty ? `\x1b[${n}m${s}\x1b[0m` : s);
const bold = c(1), dim = c(2), red = c(31), green = c(32);

export function options(argv, env = process.env) {
  const { values: v, positionals } = parseArgs({
    args: argv, allowPositionals: true,
    options: {
      focus: { type: "string" }, login: { type: "string" }, "storage-state": { type: "string" }, steps: { type: "string", default: "60" },
      engine: { type: "string" }, model: { type: "string" }, out: { type: "string", default: "leaka-report" }, show: { type: "boolean" },
      "no-verify": { type: "boolean" }, "fail-on-bugs": { type: "boolean" }, "no-sandbox": { type: "boolean" }, help: { type: "boolean", short: "h" },
    },
  });
  if (v.help || !positionals.length) return null;
  let url = positionals[0];
  if (!/^https?:\/\//.test(url)) url = `${/^(localhost|127\.|\[::1\])/.test(url) ? "http" : "https"}://${url}`;
  const steps = Number(v.steps);
  if (!Number.isInteger(steps) || steps < 5 || steps > 400) throw new Error("--steps must be a whole number from 5 to 400.");
  const login = v.login || env.LEAKA_LOGIN;
  if (login && !/^.+?:.+$/s.test(login)) throw new Error("--login must look like user:password.");
  return {
    url: new URL(url).href, focus: v.focus, login, storage: v["storage-state"] && path.resolve(v["storage-state"]), steps, engine: v.engine, model: v.model,
    out: path.resolve(v.out), show: v.show, verify: !v["no-verify"], failOnBugs: v["fail-on-bugs"], sandbox: !v["no-sandbox"],
  };
}

// The model signs in with placeholder names. People reading the report shouldn't have to know that.
export const plain = (s) =>
  s.replace(/LEAKA_USERNAME\s*(?:\/|and|,)\s*LEAKA_PASSWORD/g, "the test account")
    .replace(/LEAKA_USERNAME/g, "the test username").replace(/LEAKA_PASSWORD/g, "the test password");

async function main() {
  if (process.argv[2] === "mcp") return (await import("./mcp.mjs")).serve();
  const o = options(process.argv.slice(2));
  if (!o) return console.log(HELP);
  const engine = pickEngine(o);

  await fetch(o.url, { redirect: "manual", signal: AbortSignal.timeout(15000) }).catch(() => {
    throw new Error(`Nothing is answering at ${o.url}. Is your app running?`);
  });
  fs.mkdirSync(o.out, { recursive: true });
  for (const f of fs.readdirSync(o.out)) if (/^bug-\d+\.png$/.test(f)) fs.unlinkSync(path.join(o.out, f));

  let secretDir;
  if (o.login) {
    // The browser types these in. The model only ever sees the two names.
    const i = o.login.indexOf(":");
    secretDir = fs.mkdtempSync(path.join(os.tmpdir(), "leaka-"));
    o.secrets = path.join(secretDir, "secrets.env");
    fs.writeFileSync(o.secrets, `LEAKA_USERNAME=${JSON.stringify(o.login.slice(0, i))}\nLEAKA_PASSWORD=${JSON.stringify(o.login.slice(i + 1))}\n`, { mode: 0o600 });
  }

  try {
    console.log(`\n${bold("Leaka")} is testing ${o.url}\n${dim(engine.name === "claude" ? "using your Claude Code" : `using ${engine.model}`)}\n`);
    ensureBrowser();
    const step = (tag) => (s) => s && console.log(dim(`  ${tag}${s}`));
    const hunt = await run(engine, o, huntPrompt(o), HUNT_SCHEMA, step(""));
    let cost = hunt.cost, bugs = hunt.data.bugs;
    const dropped = [], unsure = [];

    if (o.verify && bugs.length) {
      console.log(`\nFound ${bugs.length} possible ${bugs.length === 1 ? "bug" : "bugs"}. Reproducing each one from scratch before you see it.\n`);
      const kept = [];
      // One at a time: they share the app's data, so parallel replays would trip over each other.
      for (const [i, b] of bugs.entries()) {
        const n = i + 1;
        console.log(`  ${bold(b.title)}`);
        let r;
        try {
          r = await run(engine, o, checkPrompt(o, b, n, hunt.data.account), CHECK_SCHEMA, step("  "));
          cost += r.cost;
        } catch (e) {
          r = { data: { verdict: "could_not_check", observed: e.message } };
        }
        const { verdict, observed, screenshot } = r.data;
        if (verdict === "confirmed") kept.push({ ...b, observed, screenshot: screenshot || `bug-${n}.png` });
        else (verdict === "not_a_bug" ? dropped : unsure).push({ ...b, why: observed });
        console.log(`  ${{ confirmed: green("reproduced"), not_a_bug: dim("not a bug, left out") }[verdict] ?? dim("couldn't replay it, listed separately")}\n`);
      }
      bugs = kept;
    }

    const rank = { high: 0, medium: 1, low: 2 };
    const report = {
      url: o.url, date: new Date().toLocaleString("en-GB", { dateStyle: "long", timeStyle: "short" }), engine: engine.name === "claude" ? "Claude Code" : engine.model,
      verified: o.verify, bugs: bugs.sort((a, b) => rank[a.severity] - rank[b.severity]), covered: hunt.data.covered, unsure, dropped,
    };
    for (const b of [...report.bugs, ...unsure, ...dropped]) {
      for (const k of ["title", "expected", "actual", "observed", "why"]) if (b[k]) b[k] = plain(b[k]);
      b.steps = b.steps.map(plain);
    }
    fs.writeFileSync(path.join(o.out, "report.json"), JSON.stringify(report, null, 2));
    fs.writeFileSync(path.join(o.out, "report.md"), markdown(report));
    const file = path.join(o.out, "report.html");
    fs.writeFileSync(file, html(report, o.out));

    console.log(`\n${bold(report.bugs.length ? red(headline(report)) : green(headline(report)))}`);
    for (const b of report.bugs) console.log(`  ${b.severity.padEnd(6)} ${b.title}`);
    console.log(`\nReport: ${pathToFileURL(file)}${engine.name === "api" && cost ? dim(`\nModel cost: $${cost.toFixed(3)}`) : ""}\n`);
    if (o.failOnBugs && report.bugs.length) process.exitCode = 1;
  } finally {
    if (secretDir) fs.rmSync(secretDir, { recursive: true, force: true });
    // The browser's page dumps can hold account data, and nobody reads them.
    for (const f of fs.readdirSync(o.out)) if (SCRATCH.test(f)) fs.unlinkSync(path.join(o.out, f));
  }
}

const invoked = process.argv[1] && fs.realpathSync(process.argv[1]) === fs.realpathSync(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1").replace(/%20/g, " "));
if (invoked) main().catch((e) => { console.error(`\n${red("Leaka stopped:")} ${e.message}\n`); process.exitCode = 2; });
