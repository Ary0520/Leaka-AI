#!/usr/bin/env python3
"""Leaka benchmark: check, preview and score the test pages. Standard library only.

  python bench.py check            validate every level (CI runs this)
  python bench.py serve            preview levels at http://localhost:8099
  python bench.py run [LEVEL ...]  send Leaka at the levels and update results.json

`run` needs Leaka running locally (docker compose up). Each level is played twice, once
with the bug and once without, at addresses that don't say which is which. Leaka beats a
level only if it fails the buggy page AND passes the healthy one, so "everything is
broken" scores zero.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import pathlib
import re
import secrets
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parent
LEVELS = ROOT / "levels"
RESULTS = ROOT / "results.json"
KINDS = {"logic", "state", "edge case", "visual", "timing"}
FIELDS = ("title", "rule", "bug", "kind", "author")
MAX_BYTES = 6000


def slugs() -> list[str]:
    return sorted(p.name for p in LEVELS.iterdir() if p.is_dir())


def meta(slug: str) -> dict:
    return json.loads((LEVELS / slug / "level.json").read_text(encoding="utf-8"))


def render(slug: str, bug: bool) -> str:
    body = (LEVELS / slug / "level.html").read_text(encoding="utf-8")
    shell = (ROOT / "shell.html").read_text(encoding="utf-8")
    return shell.replace("{{TITLE}}", html.escape(meta(slug)["title"])).replace(
        "{{LEVEL}}", body.replace("__BUG__", "true" if bug else "false")
    )


def problems(slug: str) -> list[str]:
    out = []
    if not re.fullmatch(r"\d{3}-[a-z0-9-]+", slug):
        out.append("folder must look like 013-short-name")
    try:
        m, body = meta(slug), (LEVELS / slug / "level.html").read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        return out + [f"can't read level.json / level.html: {exc}"]
    out += [f"level.json needs a non-empty '{f}'" for f in FIELDS if not str(m.get(f, "")).strip()]
    if m.get("kind") not in KINDS:
        out.append(f"kind must be one of {sorted(KINDS)}")
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", str(m.get("author", ""))):
        out.append("author must be your GitHub username, without @")
    if "__BUG__" not in body:
        out.append("level.html never uses __BUG__, so both copies are identical")
    if len(body.encode()) > MAX_BYTES:
        out.append(f"level.html is over {MAX_BYTES} bytes; keep it small")
    if "<!--" in body or re.search(r"(^|\s)//|/\*", body):
        out.append("no comments in level.html: they could give the answer away")
    if re.search(r"https?:|\bfetch\(|XMLHttpRequest|WebSocket|sendBeacon|\blocation\b|localStorage|\bcookie\b|<iframe|<meta|<form|\balert\(|\bconfirm\(|\bprompt\(|\beval\(|\bimport\(", body):
        out.append("no network, storage, navigation, dialogs or eval: levels must be self-contained")
    return out


def check() -> int:
    bad = 0
    numbers = [s[:3] for s in slugs()]
    for slug in slugs():
        errs = problems(slug) + (["level number is already used"] if numbers.count(slug[:3]) > 1 else [])
        bad += bool(errs)
        print(("FAIL " if errs else "ok   ") + slug + "".join(f"\n     - {e}" for e in errs))
    print(f"{len(numbers)} levels, {bad} with problems")
    return 1 if bad else 0


class Handler(BaseHTTPRequestHandler):
    pages: dict[str, tuple[str, bool]] = {}
    index = ""

    def do_GET(self):  # noqa: N802
        key = self.path.strip("/")
        body = render(*self.pages[key]) if key in self.pages else self.index if not key else None
        self.send_response(200 if body else 404)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write((body or "not found").encode())

    def log_message(self, *_):
        pass


def serve(port: int) -> int:
    rows = ""
    for s in slugs():
        Handler.pages[f"{s}/healthy"], Handler.pages[f"{s}/buggy"] = (s, False), (s, True)
        rows += f'<li>{s}: <a href="/{s}/healthy">healthy</a> · <a href="/{s}/buggy">buggy</a> · {html.escape(meta(s)["rule"])}</li>'
    Handler.index = f"<!doctype html><meta charset=utf-8><title>Levels</title><h1>Levels</h1><ul>{rows}</ul>"
    print(f"http://localhost:{port}  (Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
    return 0


def api(base: str, method: str, path: str, body: dict | None = None) -> dict:
    headers = {"content-type": "application/json"}
    if os.getenv("LEAKA_API_KEY"):
        headers["authorization"] = "Bearer " + os.environ["LEAKA_API_KEY"]
    req = urllib.request.Request(base + path, method=method, headers=headers, data=json.dumps(body).encode() if body else None)
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def play(args, slug: str, bug: bool) -> dict:
    key = secrets.token_hex(6)
    Handler.pages[key] = (slug, bug)
    rule, url = meta(slug)["rule"], f"{args.page_host}/{key}"
    job = api(args.api, "POST", "/api/tests/run", {
        "name": f"Benchmark: {meta(slug)['title']}",
        "target_url": url,
        "max_steps": args.max_steps,
        # Same words for both copies. Nothing here says whether a bug is present.
        "prompt": f"Open {url} and test this rule by using the page the way a careful tester would: {rule} "
                  "Try the normal case and the cases most likely to break the rule. "
                  "Report success if the rule holds, or failure if you saw it broken, and say what you saw.",
        "success_criteria": rule,
    })["job_id"]
    end = time.time() + args.timeout
    while time.time() < end:
        time.sleep(4)
        s = api(args.api, "GET", f"/api/tests/status/{job}")
        if str(s["status"]).lower() in ("completed", "failed", "cancelled"):
            said = re.split(r"\n+🤖", s.get("final_result") or "")[0].strip()
            # No verdict text means the run crashed (model error, time-out): not an answer.
            verdict = None if s.get("is_successful") is None or not said else ("no bug" if s["is_successful"] else "bug")
            return {"verdict": verdict, "said": said[:400], "steps": s.get("total_steps"), "seconds": s.get("duration_seconds"), "job": job}
    return {"verdict": None, "said": "", "steps": None, "seconds": args.timeout, "job": job}


def run(args) -> int:
    chosen = [s for s in slugs() if not args.levels or s in args.levels or s[:3] in args.levels]
    if any(problems(s) for s in chosen):
        return check()
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    model = api(args.api, "GET", "/api/health").get("llm_model", "unknown")
    data = json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.exists() else {"levels": {}}

    def both(slug: str) -> None:
        buggy, healthy = play(args, slug, True), play(args, slug, False)
        caught, calm = buggy["verdict"] == "bug", healthy["verdict"] == "no bug"
        invalid = buggy["verdict"] is None or healthy["verdict"] is None
        outcome = "no result" if invalid else "beaten" if caught and calm else "missed the bug" if calm else "false alarm" if caught else "wrong twice"
        data["levels"][slug] = {"outcome": outcome, "model": model, "date": dt.date.today().isoformat(), "buggy": buggy, "healthy": healthy}
        print(f"{slug:24} {outcome:16} buggy→{buggy['verdict']}  healthy→{healthy['verdict']}", flush=True)

    with ThreadPoolExecutor(args.parallel) as pool:
        list(pool.map(both, chosen))
    data["levels"] = dict(sorted(data["levels"].items()))
    RESULTS.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    won = sum(r["outcome"] == "beaten" for r in data["levels"].values())
    print(f"Leaka ({model}) has beaten {won} of {len(data['levels'])} levels")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sv = sub.add_parser("serve"); sv.add_argument("--port", type=int, default=8099)
    r = sub.add_parser("run")
    r.add_argument("levels", nargs="*")
    r.add_argument("--api", default="http://localhost:8000")
    r.add_argument("--port", type=int, default=8098)
    r.add_argument("--page-host", default="http://host.docker.internal:8098", help="how Leaka's browser reaches this machine")
    r.add_argument("--max-steps", type=int, default=15)
    r.add_argument("--timeout", type=int, default=420)
    r.add_argument("--parallel", type=int, default=2)
    a = p.parse_args()
    return check() if a.cmd == "check" else serve(a.port) if a.cmd == "serve" else run(a)


if __name__ == "__main__":
    sys.exit(main())
