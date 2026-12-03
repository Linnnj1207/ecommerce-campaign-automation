"""Present the fixed demo jobs to a local n8n instance over loopback."""
from __future__ import annotations

import csv
import hmac
import json
import os
import subprocess
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JOBS = {
    "/jobs/proposal": (
        ["src/proposal_gen.py", "--month", "2026-12", "--from-json",
         "data/AI回應/提案_審查修訂_2026-12.json", "--out", "outputs/提案_2026-12_毛利重算.csv"],
        "outputs/提案_2026-12_毛利重算.csv",
    ),
    "/jobs/coupon-report": (["src/coupon_report.py", "--month", "2026-10"], "outputs/優惠碼成效_2026-10.xlsx"),
    "/jobs/ads-report": (
        ["src/weekly_report.py", "--today", "2026-11-27"],
        "outputs/投廣週報_2026-11-16_2026-11-22.xlsx",
    ),
    "/jobs/replay": (["run_all.py"], "outputs/展示首頁.html"),
    "/jobs/coupon-gen": (["src/coupon_gen.py", "--proposals", "data/提案_2026-12_AI草稿.csv"],
                         "outputs/優惠碼設定_2026-12.xlsx"),
    "/jobs/creative-copy": (
        ["src/creative_gen.py", "copy", "--month", "2026-12",
         "--proposals", "data/提案_2026-12_AI草稿.csv", "--from-json",
         "outputs/素材_2026-12/素材_AI回應_2026-12.json"],
        "outputs/素材_2026-12/文案_2026-12.xlsx",
    ),
    "/jobs/dashboard-data": (
        ["src/dashboard_data.py", "outputs/投廣週報_2026-11-16_2026-11-22.xlsx",
         "data/2026年優惠規劃.xlsx", "data/官網訂單匯出_20261001-20261127.csv",
         "outputs/儀表板資料.json"],
        "outputs/儀表板資料.json",
    ),
    "/jobs/dashboard-index": (["src/demo_index.py"], "outputs/展示首頁.html"),
    "/jobs/creative-compose": (["src/creative_gen.py", "compose", "--month", "2026-12",
                                "--proposals", "data/提案_2026-12_AI草稿.csv"], "outputs/素材_2026-12/成品"),
    "/jobs/creative-video": (["src/creative_gen.py", "video", "--month", "2026-12",
                              "--proposals", "data/提案_2026-12_AI草稿.csv"], "outputs/素材_2026-12/成品"),
}
PROPOSALS = ROOT / "data" / "提案_2026-12_AI草稿.csv"
OUTPUTS = {
    "① 12 月活動提案": ["outputs/提案_2026-12_毛利重算.csv"],
    "② 12 月優惠碼": ["outputs/優惠碼_2026-12.txt", "outputs/優惠碼設定_2026-12.xlsx"],
    "③ 10 月優惠碼成效": ["outputs/優惠碼成效_2026-10.xlsx"],
    "④ 12 月文案素材與短影音": ["outputs/素材_2026-12/文案_2026-12.xlsx", "outputs/素材_2026-12/成品"],
    "本機儀表板": ["outputs/儀表板資料.json", "outputs/展示首頁.html"],
    "⑤ 11/16–11/22 投廣週報": ["outputs/投廣週報_2026-11-16_2026-11-22.xlsx", "outputs/投廣週報_主管摘要_2026-11-16.md"],
}


def approval_status() -> dict:
    """R05、R08：列出提案審核狀態，只有「審核通過」才往下產碼與做素材。"""
    with open(PROPOSALS, encoding="utf-8-sig") as f:
        rows = [{"提案": r["提案編號"], "活動": r["活動名稱"], "審核狀態": r["審核狀態"]} for r in csv.DictReader(f)]
    approved = [r for r in rows if r["審核狀態"] == "審核通過"]
    return {"approved_count": len(approved), "approved": approved,
            "blocked": [r for r in rows if r["審核狀態"] != "審核通過"]}


def outputs_summary() -> dict:
    """五項驗收產出：檔案是否存在、更新時間；成品資料夾列出檔名。"""
    out = {}
    for title, paths in OUTPUTS.items():
        items = []
        for p in paths:
            fp = ROOT / p
            if fp.is_dir():
                files = sorted(x.name for x in fp.iterdir() if x.is_file())
                items.append({"path": p, "files": files, "count": len(files)})
            else:
                items.append({"path": p, "exists": fp.is_file(),
                              "updated": datetime.fromtimestamp(fp.stat().st_mtime).strftime("%Y-%m-%d %H:%M") if fp.is_file() else None})
        out[title] = items
    codes = ROOT / "outputs" / "優惠碼_2026-12.txt"
    out["12 月優惠碼字串"] = codes.read_text(encoding="utf-8").strip() if codes.is_file() else ""
    return out


INFO = {"/jobs/approval-status": approval_status, "/jobs/outputs": outputs_summary}


class JobsHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            self.respond(200, {"ready": True})
        else:
            self.respond(404, {"error": "unknown_route"})

    def do_POST(self):
        expected = self.server.job_token.encode("utf-8")
        received = self.headers.get("X-Lumi-Job-Token", "").encode("utf-8")
        if not hmac.compare_digest(expected, received):
            self.respond(401, {"error": "invalid_job_token"})
            return
        if self.headers.get("Content-Length", "0") != "0" or self.headers.get("Transfer-Encoding"):
            self.respond(400, {"error": "job_body_not_supported"})
            return
        if self.path in INFO:
            try:
                self.respond(200, INFO[self.path]())
            except Exception as e:  # noqa: BLE001
                self.respond(500, {"error": "info_failed", "detail": str(e)})
            return
        job = JOBS.get(self.path)
        if not job:
            self.respond(404, {"error": "unknown_job"})
            return
        if self.path in {"/jobs/coupon-gen", "/jobs/creative-copy", "/jobs/creative-compose", "/jobs/creative-video"}:
            if not approval_status()["approved_count"]:
                self.respond(409, {"error": "no_approved_proposals"})
                return
        args, output = job
        target = ROOT / output
        before = {p.name: p.stat().st_mtime_ns for p in target.glob("*") if p.is_file()}
        try:
            result = subprocess.run([sys.executable, *args], cwd=ROOT, timeout=480, check=False)
        except subprocess.TimeoutExpired:
            self.respond(504, {"error": "job_timed_out"})
            return
        suffix = {"/jobs/creative-compose": ".png", "/jobs/creative-video": ".mp4"}.get(self.path)
        if suffix:
            available = any(p.stat().st_mtime_ns != before.get(p.name) for p in target.glob(f"*{suffix}"))
        else:
            available = target.is_file()
        if result.returncode or not available:
            self.respond(500, {"error": "job_failed", "exit_code": result.returncode})
            return
        self.respond(200, {"job": self.path.removeprefix("/jobs/"), "output": output})

    def respond(self, status, payload):
        content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


if __name__ == "__main__":
    token = os.environ.get("LUMI_JOB_TOKEN", "")
    if len(token) < 24:
        raise SystemExit("Set LUMI_JOB_TOKEN to a randomly generated token of at least 24 characters.")
    port = int(os.environ.get("LUMI_JOBS_PORT", "8791"))
    with HTTPServer(("127.0.0.1", port), JobsHandler) as server:
        server.job_token = token
        print(f"lumi local jobs: http://127.0.0.1:{port}", flush=True)
        server.serve_forever()
