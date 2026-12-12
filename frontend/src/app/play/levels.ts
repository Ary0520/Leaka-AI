import fs from "node:fs";
import path from "node:path";

// Reads frontend/arena at build time, so adding a level is just adding a folder.

export type Verdict = "bug" | "no bug" | null;
export type Outcome = "beaten" | "missed the bug" | "false alarm" | "wrong twice" | "no result";

export interface Level {
  slug: string;
  title: string;
  rule: string;
  bug: string;
  kind: string;
  author: string;
  /** Full HTML documents for a sandboxed iframe. */
  pages: { healthy: string; buggy: string };
  ai: { healthy: Verdict; buggy: Verdict; saidHealthy: string; saidBuggy: string; outcome: Outcome } | null;
}

const ROOT = path.join(process.cwd(), "arena");
const read = (...p: string[]) => fs.readFileSync(path.join(ROOT, ...p), "utf8");
const escapeHtml = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** The AI's own words, cut at a word. The full text stays in results.json. */
const shorten = (text: string, max = 180) =>
  text.length <= max ? text : text.slice(0, max).replace(/\s+\S*$/, "") + "…";

export function loadArena(): { levels: Level[]; model: string | null } {
  const shell = read("shell.html");
  const results = fs.existsSync(path.join(ROOT, "results.json")) ? JSON.parse(read("results.json")).levels : {};
  const slugs = fs
    .readdirSync(path.join(ROOT, "levels"), { withFileTypes: true })
    .filter((d) => d.isDirectory())
    .map((d) => d.name)
    .sort();

  const levels = slugs.map((slug): Level => {
    const meta = JSON.parse(read("levels", slug, "level.json"));
    const body = read("levels", slug, "level.html");
    const page = (bug: boolean) =>
      shell
        .replace("{{TITLE}}", () => escapeHtml(meta.title))
        .replace("{{LEVEL}}", () => body.replaceAll("__BUG__", String(bug)));
    const r = results[slug];
    return {
      slug,
      title: meta.title,
      rule: meta.rule,
      bug: meta.bug,
      kind: meta.kind,
      author: meta.author,
      pages: { healthy: page(false), buggy: page(true) },
      ai: r
        ? {
            healthy: r.healthy.verdict,
            buggy: r.buggy.verdict,
            saidHealthy: shorten(r.healthy.said),
            saidBuggy: shorten(r.buggy.said),
            outcome: r.outcome,
          }
        : null,
    };
  });

  const models = Object.values(results).map((r) => (r as { model: string }).model);
  return { levels, model: models[0] ?? null };
}
