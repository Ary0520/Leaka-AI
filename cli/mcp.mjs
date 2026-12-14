// `leaka mcp`: the same bug hunt as two tools, for Cursor, Codex, Claude Desktop and other MCP clients.
// A hunt takes minutes and clients give up on slow calls, so one tool starts it and the other waits in short turns.
import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

const TOOLS = [
  {
    name: "test_app",
    description: "Start testing a running web app in a real browser by using it like a person would. Reports only bugs that reproduce twice. Only for apps the user owns, on localhost or staging. Returns an id at once; then call get_report until it is done (2 to 10 minutes).",
    inputSchema: {
      type: "object", required: ["url"],
      properties: {
        url: { type: "string", description: "Where the app is running, e.g. http://localhost:3000" },
        focus: { type: "string", description: "What to test, e.g. 'adding and removing cart items, and the total'" },
        steps: { type: "integer", minimum: 5, maximum: 400, description: "How long to look, in browser actions. Default 60" },
      },
    },
  },
  {
    name: "get_report",
    description: "Wait up to 45 seconds for a test started with test_app. Returns its progress, or the finished report.",
    inputSchema: { type: "object", required: ["id"], properties: { id: { type: "string" } } },
  },
];

const jobs = new Map();

function start({ url, focus, steps }) {
  if (typeof url !== "string" || url.startsWith("-")) throw new Error("url is required");
  const id = randomBytes(4).toString("hex");
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "leaka-report-"));
  const args = [fileURLToPath(new URL("./leaka.mjs", import.meta.url)), "--out", out];
  if (focus) args.push(`--focus=${focus}`);
  if (steps) args.push(`--steps=${steps}`);
  const child = spawn(process.execPath, [...args, "--", url], { stdio: ["ignore", "pipe", "pipe"] });
  const job = { out, log: [], code: null };
  for (const s of [child.stdout, child.stderr]) createInterface({ input: s }).on("line", (l) => l.trim() && job.log.push(l.trim()));
  job.done = new Promise((ok) => child.on("close", (code) => ok((job.code = code ?? 2))));
  jobs.set(id, job);
  return `Started. Call get_report with id "${id}" until it is done.`;
}

async function report({ id }) {
  const job = jobs.get(id);
  if (!job) throw new Error(`No test with id ${id}`);
  let timer;
  await Promise.race([job.done, new Promise((ok) => (timer = setTimeout(ok, 45000)))]);
  clearTimeout(timer);
  if (job.code === null) return `Still testing. Latest steps:\n${job.log.slice(-5).join("\n")}\n\nCall get_report again.`;
  const file = path.join(job.out, "report.md");
  if (!fs.existsSync(file)) throw new Error(job.log.slice(-3).join("\n"));
  return `${fs.readFileSync(file, "utf8")}\nWith screenshots: ${path.join(job.out, "report.html")}`;
}

export function handle({ method, params }) {
  if (method === "initialize") return { protocolVersion: params?.protocolVersion || "2025-06-18", capabilities: { tools: {} }, serverInfo: { name: "leaka", version: "0.1.1" } };
  if (method === "ping") return {};
  if (method === "tools/list") return { tools: TOOLS };
  if (method === "tools/call") {
    const run = { test_app: start, get_report: report }[params.name];
    if (!run) throw Object.assign(new Error(`Unknown tool ${params.name}`), { code: -32602 });
    return Promise.resolve().then(() => run(params.arguments || {})).then(
      (text) => ({ content: [{ type: "text", text }] }),
      (e) => ({ content: [{ type: "text", text: e.message }], isError: true }),
    );
  }
  throw Object.assign(new Error(`Unknown method ${method}`), { code: -32601 });
}

export function serve() {
  const send = (m) => process.stdout.write(JSON.stringify({ jsonrpc: "2.0", ...m }) + "\n");
  createInterface({ input: process.stdin }).on("line", async (line) => {
    let m;
    try { m = JSON.parse(line); } catch { return; }
    if (m.id === undefined) return; // a notification
    try { send({ id: m.id, result: await handle(m) }); } catch (e) { send({ id: m.id, error: { code: e.code || -32603, message: e.message } }); }
  }).on("close", () => process.exit(0));
}
