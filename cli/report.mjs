// One HTML file you can send to anyone, and Markdown for pull requests and issues.
import fs from "node:fs";
import path from "node:path";

const REPO = "https://github.com/Ary0520/Leaka-AI";
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
export const headline = (r) => (r.bugs.length ? `${plural(r.bugs.length, "bug")} found` : "No bugs found");

function picture(out, file) {
  // The model names the file, so never follow it out of the report folder.
  const p = path.join(out, path.basename(file || ""));
  return file && fs.existsSync(p) ? `data:image/png;base64,${fs.readFileSync(p).toString("base64")}` : null;
}

export function html(r, out) {
  const bugs = r.bugs.map((b, i) => {
    const img = picture(out, b.screenshot);
    return `<article><div><h2>${i + 1}. ${esc(b.title)}</h2><p class="sev ${esc(b.severity)}">${esc(b.severity)} severity</p>
<h3>Steps</h3><ol>${b.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>
<dl><dt>Expected</dt><dd>${esc(b.expected)}</dd><dt>What happened</dt><dd>${esc(b.observed || b.actual)}</dd></dl></div>
${img ? `<a href="${img}" target="_blank"><img src="${img}" alt="Screenshot of bug ${i + 1}"></a>` : ""}</article>`;
  }).join("");
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Leaka report: ${esc(r.url)}</title><style>
*{box-sizing:border-box;min-width:0}body{margin:0;font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif;color:#15171c;background:#fff}
header{background:#15171c;color:#fff;padding:44px max(20px,calc(50vw - 560px))}h1{font-size:44px;line-height:1.1;margin:0 0 8px}header p{margin:0;color:#c3c7d1;overflow-wrap:anywhere}
main{padding:8px max(20px,calc(50vw - 560px)) 56px}article{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:36px;padding:36px 0;border-bottom:1px solid #dfe2e8}
h2{font-size:24px;line-height:1.25;margin:0 0 4px}h3,dt{font-size:15px;font-weight:650;margin:16px 0 4px}ol{margin:0;padding-left:22px}dd{margin:0;overflow-wrap:anywhere}li{overflow-wrap:anywhere}
.sev{margin:0;color:#5b6170}.sev.high{color:#b3261e;font-weight:650}img{width:100%;border:1px solid #cfd3db;border-radius:8px}
footer{color:#5b6170;font-size:15px}a{color:#2b4fd0}@media(max-width:800px){article{grid-template-columns:1fr}h1{font-size:34px}}</style></head><body>
<header><h1>${headline(r)}</h1><p>${esc(r.url)}, ${esc(r.date)}</p></header><main>${bugs}
<footer>${r.unsure.length ? `<h3>Seen once, couldn't be replayed</h3><ul>${r.unsure.map((b) => `<li>${esc(b.title)}: ${esc(b.actual)}</li>`).join("")}</ul>` : ""}${r.covered.length ? `<h3>Tried and working</h3><ul>${r.covered.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>` : ""}
<p>${r.verified ? `Every bug above was reproduced a second time in a fresh browser. ${r.dropped.length ? `${plural(r.dropped.length, "other claim")} turned out to be wrong and ${r.dropped.length === 1 ? "was" : "were"} left out.` : ""}` : "These findings were not double-checked (--no-verify)."} Made with <a href="${REPO}">Leaka</a>.</p></footer></main></body></html>`;
}

export function markdown(r) {
  const line = (s) => String(s).replace(/\s*\n\s*/g, " ").replace(/</g, "&lt;").replace(/@(?=\w)/g, "@​");
  const bugs = r.bugs.map((b, i) => `<details${i ? "" : " open"}><summary><b>${line(b.title)}</b> (${line(b.severity)})</summary>

${b.steps.map((s, n) => `${n + 1}. ${line(s)}`).join("\n")}

**Expected:** ${line(b.expected)}
**What happened:** ${line(b.observed || b.actual)}
</details>`);
  return [
    `### ${headline(r)}`,
    r.bugs.length && r.verified ? "Each one was reproduced twice, the second time in a fresh browser." : "",
    ...bugs,
    r.unsure.length ? `<details><summary>${plural(r.unsure.length, "more")} seen once, couldn't be replayed</summary>\n\n${r.unsure.map((b) => `- ${line(b.title)}: ${line(b.actual)}`).join("\n")}\n</details>` : "",
    r.covered.length ? `<details><summary>${plural(r.covered.length, "thing")} tried and working</summary>\n\n${r.covered.map((c) => `- ${line(c)}`).join("\n")}\n</details>` : "",
    `<sub>Tested ${line(r.url)} with <a href="${REPO}">Leaka</a></sub>`,
  ].filter(Boolean).join("\n\n") + "\n";
}
