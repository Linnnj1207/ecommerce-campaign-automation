"""一次跑完所有驗收產出（題目設定今天 = 2026-11-27）。

    python run_all.py

不呼叫任何 AI API：提案用存下的 Gemini 回應重算毛利，圖片與影片片段用已生成的檔案，
展示時不怕額度用完或模型滿載。要重新請 AI 發想，請個別執行 proposal_gen.py、creative_gen.py copy。

人工步驟（照逐字稿保留給人做）不在這裡：主管核准提案（R05、R08）、碼貼進官網後台（R17）、
生圖與影片片段（免費金鑰無生圖 API）、行銷確認腳本（R24）。
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MONTH = "2026-12"
PROPOSALS = f"data/提案_{MONTH}_AI草稿.csv"          # 已含主管核准結果，run_all 不覆蓋它
AI_RESPONSE = f"data/AI回應/提案_審查修訂_{MONTH}.json"
MUSIC = f"outputs/素材_{MONTH}/背景音樂.m4a"

# （標題, 指令, 是否必要）—— 非必要的步驟失敗只提醒，不中斷
STEPS = [
    ("10 月優惠碼成效（R18、R19）",
     ["src/coupon_report.py", "--month", "2026-10"], True),
    ("12 月提案毛利重算（R03、R04、R06，用存下的 Gemini 回應，不呼叫 API）",
     ["src/proposal_gen.py", "--month", MONTH, "--from-json", AI_RESPONSE,
      "--out", f"outputs/提案_{MONTH}_毛利重算.csv"], True),
    ("12 月優惠碼（R08、R10–R17，只產已核准提案）",
     ["src/coupon_gen.py", "--proposals", PROPOSALS], True),
    ("11/16–11/22 投廣週報（R26–R37）",
     ["src/weekly_report.py", "--today", "2026-11-27"], True),
    ("加碼追蹤（R32、R33）",
     ["src/scale_monitor.py", "--today", "2026-11-27"], True),
    ("活動毛利檢討：實際 vs 提案預估（加分項）",
     ["src/margin_review.py", "--today", "2026-11-27"], False),
    ("素材 A/B 比較（加分項）",
     ["src/ab_test.py", "--today", "2026-11-27"], False),
    ("素材淨貢獻：近一個月哪支素材真的有賺（月底回饋，加分項）",
     ["src/creative_profit.py", "--today", "2026-11-27"], False),
    ("12 月各平台文案與腳本草稿（使用已保存的 Gemini 回應）",
     ["src/creative_gen.py", "copy", "--month", MONTH, "--proposals", PROPOSALS,
      "--from-json", f"outputs/素材_{MONTH}/素材_AI回應_{MONTH}.json"], True),
    ("12 月方圖、直圖疊字（R20–R22）",
     ["src/creative_gen.py", "compose", "--month", MONTH, "--proposals", PROPOSALS], False),
    ("短影音：投短影音平台、腳本已確認的提案（D261202、D261203；R22–R24）",
     ["src/creative_gen.py", "video", "--month", MONTH, "--proposals", PROPOSALS], False),
    ("短影音加旁白與音樂（需要 Windows 內建中文語音）",
     ["src/creative_gen.py", "audio", "--month", MONTH, "--proposals", PROPOSALS,
      "--music", MUSIC, "--music-start", "0"], False),
    ("展示首頁與提案瀏覽", ["src/demo_index.py"], True),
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
  12 月提案       {PROPOSALS}（核准結果）、outputs/提案_{MONTH}_毛利重算.csv（重算驗證）
  12 月優惠碼     outputs/優惠碼_{MONTH}.txt、優惠碼設定_{MONTH}.xlsx
  投廣週報        outputs/投廣週報_2026-11-16_2026-11-22.xlsx、主管摘要 .md
  加分項          outputs/活動毛利檢討_2026-11-27.xlsx、素材AB比較_2026-11-27.xlsx、素材淨貢獻_2026-11-27.xlsx
  12 月素材       outputs/素材_{MONTH}/文案_{MONTH}.xlsx、成品/（方圖、直圖、短影音）""")
for w in warnings:
    print(f"⚠ 略過：{w}（成品沒有被覆蓋，GitHub 上的版本仍可使用）")
