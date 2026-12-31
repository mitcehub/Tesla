#!/usr/bin/env python3
"""Serve a small, read-only progress view for the Tesla USB Root project."""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


PROJECT_ROOT = Path(__file__).resolve().parent
PROGRESS_DIR = PROJECT_ROOT / "docs" / "progress"
PROGRESS_DOCS = (
    "tesla-usb-root-review.md",
    "tesla-usb-root-fix-summary.md",
    "tesla-usb-root-issue3-fix.md",
    "tesla-usb-root-webcam-locale-patch.md",
)


def _git(*args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(PROJECT_ROOT), *args],
            check=True,
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip()


def _read_sections(text: str, section_name: str) -> list[str]:
    match = re.search(
        rf"^##\s+{re.escape(section_name)}\s*$\n(.*?)(?=^##\s|\Z)",
        text,
        re.MULTILINE | re.DOTALL,
    )
    if not match:
        return []
    return [line.strip()[2:].strip() for line in match.group(1).splitlines() if line.strip().startswith("- ")]


def _feature_rows(readme: str) -> list[dict[str, str]]:
    rows = []
    for item in _read_sections(readme, "功能"):
        match = re.match(r"\*\*(.+?)\*\*：?\s*(.*)", item)
        if match:
            rows.append({"name": match.group(1), "summary": match.group(2)})
    return rows


def _progress_documents() -> list[dict[str, str]]:
    documents = []
    for name in PROGRESS_DOCS:
        path = PROGRESS_DIR / name
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        title = next((line.lstrip("# ").strip() for line in text.splitlines() if line.startswith("# ")), name)
        documents.append({"title": title, "text": text})
    return documents


def build_progress() -> dict[str, object]:
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    tracked = _git("ls-files")
    test_files = _git("ls-files", "tests/test_*.py")
    status = _git("status", "--porcelain", "--untracked-files=all")
    commit = _git("log", "-1", "--format=%H%x00%cI%x00%s")
    branch = _git("branch", "--show-current")

    commit_info = None
    if commit:
        parts = commit.split("\x00", 2)
        if len(parts) == 3:
            commit_info = {"hash": parts[0], "date": parts[1], "subject": parts[2]}

    return {
        "project": "Tesla USB Root",
        "repository": {
            "branch": branch or "unknown",
            "commit": commit_info,
            "working_tree": "clean" if status == "" else "has changes",
            "changed_paths": len(status.splitlines()) if status else 0,
            "tracked_files": len(tracked.splitlines()) if tracked else 0,
            "test_files": len(test_files.splitlines()) if test_files else 0,
        },
        "features": _feature_rows(readme),
        "limitations": _read_sections(readme, "已知限制"),
        "records": _progress_documents(),
        "access": "read-only",
    }


PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark"><title>Tesla USB Root · 进度</title>
<style>
:root{font:16px/1.55 system-ui,-apple-system,"PingFang SC",sans-serif;color-scheme:light dark;--bg:#f4f6f8;--card:#fff;--ink:#18212b;--muted:#5d6875;--line:#e1e6eb;--accent:#c62828}
@media(prefers-color-scheme:dark){:root{--bg:#111519;--card:#1a2026;--ink:#e9edf1;--muted:#a9b2bc;--line:#303942;--accent:#ff6d68}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink)}main{max-width:900px;margin:auto;padding:20px 14px 48px}header{padding:12px 2px 18px}h1{font-size:1.55rem;margin:0 0 4px}h2{font-size:1.12rem;margin:0 0 12px}.muted{color:var(--muted)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:10px;margin:0 0 14px}.card,section{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px;margin:0 0 12px}.metric{font-size:1.25rem;font-weight:700;overflow-wrap:anywhere}.label{font-size:.85rem;color:var(--muted)}ul{padding-left:1.2rem;margin:8px 0}li{margin:6px 0}.record{border-top:1px solid var(--line);padding-top:12px;margin-top:12px}.record h3{font-size:1rem;margin:0 0 6px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font: .88rem/1.5 ui-monospace,SFMono-Regular,monospace;margin:0;color:var(--muted)}.badge{display:inline-block;border:1px solid var(--line);border-radius:99px;padding:2px 9px;color:var(--muted);font-size:.8rem}button{font:inherit;border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:9px;padding:8px 12px}footer{font-size:.82rem;color:var(--muted);padding:6px 2px}
</style></head><body><main><header><h1>Tesla USB Root · 项目进度</h1><div class="muted">从仓库 README、Git 状态和导入的进度记录生成；本页只读。</div></header>
<div id="app" class="muted">正在读取进度…</div><footer>此服务只提供 GET/HEAD 查看页与进度 JSON，不加载主工具的 U 盘或车机操作 API。</footer></main>
<script>
const esc = (s) => String(s ?? "");
function card(label, value){const d=document.createElement("div");d.className="card";const v=document.createElement("div");v.className="metric";v.textContent=esc(value);const l=document.createElement("div");l.className="label";l.textContent=label;d.append(v,l);return d}
function list(items){const ul=document.createElement("ul");for(const item of items||[]){const li=document.createElement("li");li.textContent=typeof item==="string"?item:(item.name+"："+item.summary);ul.append(li)}return ul}
fetch("/api/progress",{headers:{"Accept":"application/json"},cache:"no-store"}).then(r=>{if(!r.ok)throw Error("HTTP "+r.status);return r.json()}).then(data=>{const app=document.getElementById("app");app.textContent="";const repo=data.repository, grid=document.createElement("div");grid.className="grid";grid.append(card("分支",repo.branch),card("最近提交",repo.commit?repo.commit.hash.slice(0,7):"不可用"),card("工作区",repo.working_tree),card("跟踪文件",repo.tracked_files),card("测试文件",repo.test_files),card("待提交路径",repo.changed_paths));app.append(grid);if(repo.commit){const s=document.createElement("section");const p=document.createElement("div");p.textContent=repo.commit.subject;const small=document.createElement("div");small.className="label";small.textContent="提交时间："+repo.commit.date;s.append(p,small);app.append(s)}const f=document.createElement("section");f.innerHTML="<h2>README 记录的功能</h2>";f.append(list(data.features));app.append(f);const l=document.createElement("section");l.innerHTML="<h2>README 记录的限制</h2>";l.append(list(data.limitations));app.append(l);const records=document.createElement("section");records.innerHTML="<h2>DeepSeek 工作区已有进度记录</h2>";for(const row of data.records){const article=document.createElement("article");article.className="record";const h=document.createElement("h3");h.textContent=row.title;const pre=document.createElement("pre");pre.textContent=row.text;article.append(h,pre);records.append(article)}app.append(records)}).catch(error=>{document.getElementById("app").textContent="进度读取失败："+error.message});
</script></body></html>"""


class ProgressHandler(BaseHTTPRequestHandler):
    server_version = "TeslaUSBProgress/1.0"

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if path == "/":
            self._send(200, "text/html; charset=utf-8", PAGE.encode("utf-8"))
        elif path == "/api/progress":
            payload = json.dumps(build_progress(), ensure_ascii=False).encode("utf-8")
            self._send(200, "application/json; charset=utf-8", payload)
        else:
            self._send(404, "text/plain; charset=utf-8", b"not found\n")

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_POST(self) -> None:  # noqa: N802
        self._send(405, "text/plain; charset=utf-8", b"read-only\n")

    def do_PUT(self) -> None:  # noqa: N802
        self.do_POST()

    def do_DELETE(self) -> None:  # noqa: N802
        self.do_POST()

    def log_message(self, format: str, *args: object) -> None:
        print("progress-view:", format % args)


def main() -> None:
    parser = argparse.ArgumentParser(description="Tesla USB Root read-only progress view")
    parser.add_argument("--host", default="127.0.0.1", help="bind address; use a private LAN address for phone access")
    parser.add_argument("--port", type=int, default=8687)
    args = parser.parse_args()

    try:
        address = ipaddress.ip_address(args.host)
    except ValueError:
        parser.error("provide a literal IPv4 loopback or private LAN address")
    if address.version != 4:
        parser.error("provide an IPv4 address")
    if address.is_unspecified:
        parser.error("bind a specific private LAN IP for phone access; wildcard binding is disabled")
    if not (address.is_loopback or address.is_private):
        parser.error("only loopback or private LAN addresses are allowed")

    server = ThreadingHTTPServer((args.host, args.port), ProgressHandler)
    try:
        print(f"Read-only progress view: http://{args.host}:{server.server_port}/")
        print("Press Ctrl+C to stop.")
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
