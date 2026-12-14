// Two ways to think, one browser. Both drive Microsoft's Playwright MCP server.
//   claude: the Claude Code you already have installed and signed in to. No API key.
//   api:    any OpenAI-compatible chat endpoint (OpenRouter, OpenAI, Anthropic, Ollama...).
import { spawn, spawnSync } from "node:child_process";

const PLAYWRIGHT_MCP = "@playwright/mcp@0.0.87";
const WIN = process.platform === "win32";
// Not needed to use a page as a person, and the first one runs arbitrary code.
const BLOCKED = ["browser_run_code_unsafe", "browser_file_upload", "browser_drop", "browser_network_request"];

export const browserArgs = (o) => [
  "-y", PLAYWRIGHT_MCP, "--isolated", "--browser", "chromium", "--snapshot-mode", "full", "--console-level", "error",
  "--viewport-size", "1280x800", "--output-dir", o.out, "--image-responses", "allow",
  ...(o.show ? [] : ["--headless"]),
  ...(o.sandbox === false ? ["--no-sandbox"] : []),
  ...(o.secrets ? ["--secrets", o.secrets] : []),
  ...(o.storage ? ["--storage-state", o.storage] : []),
];

export function ensureBrowser() {
  const r = spawnSync("npx", ["-y", "-p", PLAYWRIGHT_MCP, "playwright", "install", "chromium"], { encoding: "utf8", shell: WIN });
  if (r.status !== 0) throw new Error(`Couldn't install the test browser:\n${(r.stderr || r.error?.message || "").slice(-600)}`);
}

const has = (cmd) => spawnSync(cmd, ["--version"], { stdio: "ignore", shell: WIN }).status === 0;

const APIS = {
  openrouter: { key: "OPENROUTER_API_KEY", base: "https://openrouter.ai/api/v1", model: "anthropic/claude-haiku-5.5",
    headers: { "HTTP-Referer": "https://www.leaka.live", "X-OpenRouter-Title": "Leaka" } },
  anthropic: { key: "ANTHROPIC_API_KEY", base: "https://api.anthropic.com/v1", model: "claude-haiku-5-5" },
  openai: { key: "OPENAI_API_KEY", base: "https://api.openai.com/v1", model: "gpt-5.6-terra" },
};

export function pickEngine(o, env = process.env, installed = has) {
  if (env.LEAKA_BASE_URL) return { name: "api", base: env.LEAKA_BASE_URL.replace(/\/$/, ""), key: env.LEAKA_API_KEY || "none", model: o.model || env.LEAKA_MODEL };
  const named = o.engine;
  if (named === "claude" || (!named && installed("claude"))) {
    if (!installed("claude")) throw new Error("Claude Code isn't installed. Get it at https://claude.com/claude-code, or set an API key.");
    return { name: "claude", model: o.model };
  }
  for (const [name, a] of Object.entries(APIS)) {
    if ((!named || named === name) && env[a.key]) return { name: "api", provider: name, base: a.base, headers: a.headers, key: env[a.key], model: o.model || a.model };
  }
  throw new Error(
    named
      ? `--engine ${named} needs ${APIS[named]?.key ?? "to be one of: claude, " + Object.keys(APIS).join(", ")}.`
      : "Leaka needs a brain. Either install Claude Code (no API key needed), or set OPENROUTER_API_KEY, ANTHROPIC_API_KEY or OPENAI_API_KEY.",
  );
}

/** Turns a tool call into one short line for the terminal. */
export function describe(tool, a = {}) {
  const el = a.element || (/^(f\d+)?e\d+$/.test(a.target || "") ? "" : a.target) || "something";
  const t = tool.replace(/^mcp__\w+?__/, "").replace(/^browser_/, "");
  const lines = {
    navigate: () => `open ${a.url}`, click: () => `${a.doubleClick ? "double-click" : "click"} ${el}`, type: () => `type "${a.text}" in ${el}`,
    press_key: () => `press ${a.key}`, fill_form: () => `fill in ${(a.fields || []).map((f) => f.name || f.element).filter(Boolean).join(", ") || "the form"}`,
    select_option: () => `choose ${(a.values || []).join(", ")} in ${el}`, navigate_back: () => "go back", hover: () => `hover over ${el}`,
    console_messages: () => "check the console for errors", network_requests: () => "check the network for errors", take_screenshot: () => "take a screenshot",
  };
  return lines[t]?.().replace(/\s+/g, " ").slice(0, 100) ?? null;
}

export const run = (engine, o, prompt, schema, onStep) => (engine.name === "claude" ? viaClaude : viaApi)(engine, o, prompt, schema, onStep);

// ── Claude Code ──────────────────────────────────────────────────────────────
function viaClaude(engine, o, prompt, schema, onStep) {
  const mcp = { mcpServers: { browser: { command: "npx", args: browserArgs(o) } } };
  const args = [
    "-p", "--output-format", "stream-json", "--verbose", "--json-schema", JSON.stringify(schema),
    "--mcp-config", JSON.stringify(mcp), "--strict-mcp-config", "--tools", "", "--allowedTools", "mcp__browser",
    "--disallowedTools", BLOCKED.map((t) => `mcp__browser__${t}`).join(","),
    "--setting-sources", "", "--no-session-persistence", ...(engine.model ? ["--model", engine.model] : []),
  ];
  return new Promise((resolve, reject) => {
    // The prompt goes in on stdin; running in the report folder keeps the user's project files out of it.
    const p = spawn("claude", args, { cwd: o.out, stdio: ["pipe", "pipe", "pipe"] });
    let buf = "", err = "", result;
    p.stdin.end(prompt);
    p.stderr.on("data", (d) => (err += d));
    p.stdout.on("data", (d) => {
      buf += d;
      for (let i; (i = buf.indexOf("\n")) >= 0; buf = buf.slice(i + 1)) {
        let m;
        try { m = JSON.parse(buf.slice(0, i)); } catch { continue; }
        if (m.type === "assistant") for (const c of m.message.content) if (c.type === "tool_use") onStep(describe(c.name, c.input));
        if (m.type === "result") result = m;
      }
    });
    p.on("error", reject);
    p.on("close", () => {
      if (result?.structured_output) return resolve({ data: result.structured_output, cost: result.total_cost_usd || 0 });
      reject(new Error(`Claude Code stopped without an answer. ${result?.result || err.slice(-400) || ""}`.trim()));
    });
  });
}

// ── API key ──────────────────────────────────────────────────────────────────
async function connectBrowser(o) {
  const p = spawn("npx", browserArgs(o), { cwd: o.out, stdio: ["pipe", "pipe", "ignore"], shell: WIN });
  const waiting = new Map();
  let buf = "", id = 0;
  p.stdout.on("data", (d) => {
    buf += d;
    for (let i; (i = buf.indexOf("\n")) >= 0; buf = buf.slice(i + 1)) {
      try { const m = JSON.parse(buf.slice(0, i)); waiting.get(m.id)?.(m); waiting.delete(m.id); } catch { /* not a message */ }
    }
  });
  const gone = new Promise((_, no) => p.on("close", () => no(new Error("The test browser closed unexpectedly."))));
  gone.catch(() => {});
  const send = (method, params) => Promise.race([gone, new Promise((ok) => {
    waiting.set(++id, ok);
    p.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n");
  })]);
  await send("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "leaka", version: "0.1.1" } });
  p.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
  const tools = (await send("tools/list", {})).result.tools.filter((t) => !BLOCKED.includes(t.name));
  return { tools, call: async (name, args) => (await send("tools/call", { name, arguments: args })).result, close: () => p.kill() };
}

async function chat(engine, body) {
  for (let tries = 0; ; tries++) {
    const r = await fetch(`${engine.base}/chat/completions`, {
      method: "POST", headers: { "content-type": "application/json", authorization: `Bearer ${engine.key}`, ...engine.headers },
      body: JSON.stringify({ model: engine.model, ...body }),
    }).catch((e) => ({ ok: false, status: 0, text: async () => e.message }));
    if (r.ok) return r.json();
    const why = (await r.text()).slice(0, 300);
    if (tries < 4 && (r.status === 0 || r.status === 429 || r.status >= 500)) { await new Promise((s) => setTimeout(s, 2000 * 2 ** tries)); continue; }
    throw new Error(`The model API answered ${r.status}: ${why}`);
  }
}

async function viaApi(engine, o, prompt, schema, onStep) {
  const browser = await connectBrowser(o);
  try {
    const tools = [
      ...browser.tools.map((t) => ({ type: "function", function: { name: t.name, description: t.description, parameters: t.inputSchema } })),
      { type: "function", function: { name: "finish", description: "Hand in your final answer. Call this exactly once, at the end.", parameters: schema } },
    ];
    const messages = [{ role: "user", content: `${prompt}\n\nWhen you are done, call the finish tool.` }];
    const limit = o.steps + 8;
    let cost = 0;
    for (let turn = 0; turn < limit + 4; turn++) {
      const last = turn >= limit;
      if (last) messages.push({ role: "user", content: "You are out of browser actions. Call finish now with what you have." });
      // Asking, not forcing: the newest Claude models reject a forced tool call.
      const res = await chat(engine, { messages, tools });
      cost += res.usage?.cost || 0;
      const msg = res.choices?.[0]?.message;
      if (!msg) throw new Error("The model sent an empty answer.");
      messages.push({ role: "assistant", content: msg.content || "", ...(msg.tool_calls ? { tool_calls: msg.tool_calls } : {}) });
      if (!msg.tool_calls?.length) { messages.push({ role: "user", content: "Keep going with the browser tools, or call finish if you are done." }); continue; }
      const pictures = [];
      let answer;
      for (const c of msg.tool_calls) {
        let args = {}, text;
        try { args = JSON.parse(c.function.arguments || "{}"); } catch { text = "Those arguments were not valid JSON."; }
        if (c.function.name === "finish" && !text) {
          const missing = schema.required.filter((k) => args[k] === undefined);
          if (!missing.length) answer = args;
          text = missing.length ? `Missing: ${missing.join(", ")}` : "ok";
        } else if (last) {
          text = "No browser actions left. Call finish.";
        } else if (!text) {
          onStep(describe(c.function.name, args));
          const out = await browser.call(c.function.name, args);
          text = out?.content?.filter((x) => x.type === "text").map((x) => x.text).join("\n").slice(0, 24000) || "done";
          for (const x of out?.content || []) if (x.type === "image") pictures.push({ type: "image_url", image_url: { url: `data:${x.mimeType};base64,${x.data}` } });
        }
        messages.push({ role: "tool", tool_call_id: c.id, content: text });
      }
      if (answer) return { data: answer, cost };
      if (pictures.length) messages.push({ role: "user", content: [{ type: "text", text: "The screenshot:" }, ...pictures] });
      // Old page snapshots are large and out of date. Keep the last few whole.
      const old = messages.filter((m) => m.role === "tool").slice(0, -4);
      for (const m of old) if (m.content.length > 500) m.content = m.content.slice(0, 400) + "\n[older page state removed]";
    }
    throw new Error("The model never finished its report.");
  } finally {
    browser.close();
  }
}
