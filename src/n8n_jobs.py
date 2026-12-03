"""Present the fixed demo jobs to a local n8n instance over loopback."""
from __future__ import annotations

import hmac
import json
import os
import subprocess
import sys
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
}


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
        job = JOBS.get(self.path)
        if not job:
            self.respond(404, {"error": "unknown_job"})
            return
        if self.headers.get("Content-Length", "0") != "0" or self.headers.get("Transfer-Encoding"):
            self.respond(400, {"error": "job_body_not_supported"})
            return
        args, output = job
        try:
            result = subprocess.run([sys.executable, *args], cwd=ROOT, timeout=480, check=False)
        except subprocess.TimeoutExpired:
            self.respond(504, {"error": "job_timed_out"})
            return
        if result.returncode or not (ROOT / output).is_file():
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
