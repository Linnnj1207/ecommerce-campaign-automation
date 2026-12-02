"""n8n 橋接：讓跑在 Docker 裡的 n8n 呼叫本機的 Python 程式

n8n 容器裡沒有 Python，也看不到專案資料夾，所以由這支小程式在本機開一個 HTTP 服務，
n8n 用 HTTP Request 節點呼叫，這裡再去執行對應的程式，把結果用 JSON 回傳。
只開放固定幾支程式，參數格式會先檢查，不能執行任意指令。

啟動（保持視窗開著）：
    python src/n8n_bridge.py

n8n 裡的網址（Docker Desktop）：
    http://host.docker.internal:8765/weekly?today=2026-11-27
    http://host.docker.internal:8765/coupon?month=2026-11
    http://host.docker.internal:8765/health
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DEFAULT_TODAY = "2026-11-27"  # 題目設定的出報告日；資料只到 11 月，用真實今天會沒有資料


def run(script, *args):
    p = subprocess.run([sys.executable, str(ROOT / "src" / script), *args], cwd=ROOT,
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=300)
    return p.returncode, (p.stdout + p.stderr)[-2000:]


def weekly(q):
    today = q.get("today", [DEFAULT_TODAY])[0]
    if not DATE_RE.match(today):
        return 400, {"ok": False, "error": "today 格式要是 YYYY-MM-DD"}
    code, log = run("weekly_report.py", "--today", today)
    if code != 0:
        return 500, {"ok": False, "error": "週報程式失敗", "log": log}
    t = date.fromisoformat(today)
    w0 = t - timedelta(days=t.weekday() + 7)
    w1 = w0 + timedelta(days=6)
    md = OUT / f"投廣週報_主管摘要_{w0:%Y-%m-%d}.md"
    return 200, {
        "ok": True,
        "week": f"{w0:%m/%d}–{w1:%m/%d}",
        "summary": md.read_text(encoding="utf-8"),
        "excel": str(OUT / f"投廣週報_{w0:%Y-%m-%d}_{w1:%Y-%m-%d}.xlsx"),
    }


MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def money(v):
    return f"${v:,.0f}"


def coupon(q):
    """上個月優惠碼成效（R18、R19）＋異常警示：零使用、超過限用次數、期間外使用等。"""
    import pandas as pd
    month = q.get("month", [""])[0]
    if not MONTH_RE.match(month):
        return 400, {"ok": False, "error": "month 格式要是 YYYY-MM"}
    code, log = run("coupon_report.py", "--month", month)
    if code != 0:
        return 500, {"ok": False, "error": "碼成效程式失敗", "log": log}
    xlsx = OUT / f"優惠碼成效_{month}.xlsx"
    report = pd.read_excel(xlsx, sheet_name="成效")
    issues = pd.read_excel(xlsx, sheet_name="異常")

    lines = [f"【lumi 優惠碼成效】{month}", "（只計已完成訂單；成本依下單日；KOC 分潤＝完成實付×10%）", ""]
    for r in report.to_dict("records"):
        if r["使用次數"] == 0:
            lines.append(f"■ {r['優惠碼']}（{r['活動']}）：0 次使用")
            continue
        rate = "—" if pd.isna(r["淨毛利率"]) else f"{r['淨毛利率']:.1%}"
        lines.append(f"■ {r['優惠碼']}（{r['活動']}）：完成 {r['完成訂單']} 筆（取消 {r['取消']}、退貨 {r['退貨']}）、"
                     f"業績 {money(r['業績（完成實付）'])}、KOC 分潤 {money(r['KOC 分潤'])}、"
                     f"淨毛利 {money(r['淨毛利'])}（{rate}）")
    lines += ["", f"■ 異常 {len(issues)} 筆" + ("：無" if issues.empty else "")]
    lines += [f"・[{r['類型']}] {r['優惠碼']}：{r['說明']}" for r in issues.to_dict("records")]
    return 200, {
        "ok": True,
        "month": month,
        "issues": len(issues),
        "zero_use": [r["優惠碼"] for r in issues.to_dict("records") if r["類型"] == "當月零使用"],
        "summary": "\n".join(lines),
        "excel": str(xlsx),
    }


ROUTES = {
    "/health": lambda q: (200, {"ok": True}),
    "/weekly": weekly,
    "/coupon": coupon,
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        fn = ROUTES.get(u.path)
        if fn is None:
            status, body = 404, {"ok": False, "error": f"沒有這個路徑，可用：{', '.join(ROUTES)}"}
        else:
            try:
                status, body = fn(parse_qs(u.query))
            except Exception as e:  # 回傳錯誤給 n8n，不讓服務中斷
                status, body = 500, {"ok": False, "error": repr(e)}
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        print(f"[n8n] {self.address_string()} {fmt % args}", flush=True)


def main():
    ap = argparse.ArgumentParser(description="n8n 橋接服務")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    print(f"n8n 橋接服務啟動：http://{a.host}:{a.port}（Ctrl+C 停止）", flush=True)
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
