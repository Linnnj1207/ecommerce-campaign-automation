"""一次跑完所有驗收產出（題目設定今天 = 2026-11-27）。

    python run_all.py
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STEPS = [
    ("10 月優惠碼成效", ["src/coupon_report.py", "--month", "2026-10"]),
    ("12 月優惠碼", ["src/coupon_gen.py", "--proposals", "data/提案_2026-12.csv"]),
    ("11/16–11/22 投廣週報", ["src/weekly_report.py", "--today", "2026-11-27"]),
    ("加碼追蹤", ["src/scale_monitor.py", "--today", "2026-11-27"]),
]

for title, cmd in STEPS:
    print(f"\n{'=' * 60}\n▶ {title}\n{'=' * 60}")
    result = subprocess.run([sys.executable, *cmd], cwd=ROOT)
    if result.returncode != 0:
        sys.exit(f"✗ {title} 執行失敗，請看上面的錯誤訊息")

print("\n✓ 全部完成，結果在 outputs/ 資料夾")
