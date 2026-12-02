"""一次跑完所有驗收產出（題目設定今天 = 2026-11-27）。

    python run_all.py

不呼叫任何 AI API：提案用存下的 Gemini 回應重算毛利，圖片與影片片段用已生成的檔案，
展示時不怕額度用完或模型滿載。要重新請 AI 發想，請個別執行 proposal_gen.py、creative_gen.py copy。

提案讀自 ⓪ 活動主檔：config/sheets.toml 有設定試算表就讀 Google Sheets（產碼、素材狀態會回寫），
連不上或沒設定就用離線 CSV（data/提案_2026-12_AI草稿.csv），一樣跑得完。
要強制離線：LUMI_OFFLINE=1 python run_all.py

人工步驟（照逐字稿保留給人做）不在這裡：主管核准提案（R05、R08）、碼貼進官網後台（R17）、
生圖與影片片段（免費金鑰無生圖 API）、行銷確認腳本（R24）。
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MONTH = "2026-12"
PROPOSALS = f"data/提案_{MONTH}_AI草稿.csv"          # 離線備援：已含主管核准結果，run_all 不覆蓋它
AI_RESPONSE = f"data/AI回應/提案_AI回應_{MONTH}.json"
MUSIC = f"outputs/素材_{MONTH}/背景音樂.m4a"

# （標題, 指令, 是否必要）—— 非必要的步驟失敗只提醒，不中斷
STEPS = [
    ("10 月優惠碼成效（R18、R19）",
     ["src/coupon_report.py", "--month", "2026-10"], True),
    ("12 月提案毛利重算（R03、R04、R06，用存下的 Gemini 回應，不呼叫 API）",
     ["src/proposal_gen.py", "--month", MONTH, "--from-json", AI_RESPONSE,
      "--out", f"outputs/提案_{MONTH}_毛利重算.csv"], True),
    ("12 月優惠碼（R08、R10–R17，只產已核准提案）",
     ["src/coupon_gen.py", "--month", MONTH], True),
    ("11/16–11/22 投廣週報（R26–R37）",
     ["src/weekly_report.py", "--today", "2026-11-27"], True),
    ("加碼追蹤（R32、R33）",
     ["src/scale_monitor.py", "--today", "2026-11-27"], True),
    ("12 月方圖、直圖疊字（R20–R22）",
     ["src/creative_gen.py", "compose", "--month", MONTH], False),
    ("短影音：投短影音平台、腳本已確認的提案（D261202、D261203；R22–R24）",
     ["src/creative_gen.py", "video", "--month", MONTH], False),
    ("短影音加旁白與音樂（需要 Windows 內建中文語音）",
     ["src/creative_gen.py", "audio", "--month", MONTH,
      "--music", MUSIC, "--music-start", "0"], False),
]

warnings = []
for title, cmd, required in STEPS:
    print(f"\n{'=' * 60}\n▶ {title}\n{'=' * 60}")
    result = subprocess.run([sys.executable, *cmd], cwd=ROOT)
    if result.returncode != 0:
        if required:
            sys.exit(f"✗ {title} 執行失敗，請看上面的錯誤訊息")
        warnings.append(title)

print(f"""
{'=' * 60}
✓ 全部完成，結果在 outputs/ 資料夾
  10 月碼成效     outputs/優惠碼成效_2026-10.xlsx
  12 月提案       活動主檔（Google Sheets，或離線 {PROPOSALS}）、outputs/提案_{MONTH}_毛利重算.csv（重算驗證）
  12 月優惠碼     outputs/優惠碼_{MONTH}.txt、優惠碼設定_{MONTH}.xlsx
  投廣週報        outputs/投廣週報_2026-11-16_2026-11-22.xlsx、主管摘要 .md
  12 月素材       outputs/素材_{MONTH}/文案_{MONTH}.xlsx、成品/（方圖、直圖、短影音）""")
for w in warnings:
    print(f"⚠ 略過：{w}（成品沒有被覆蓋，GitHub 上的版本仍可使用）")
