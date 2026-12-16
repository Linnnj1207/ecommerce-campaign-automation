import sys, json, csv, datetime, openpyxl

weekly_xlsx, plan_xlsx, orders_csv, out_json = sys.argv[1:5]

def rows(ws):
    return [[v for v in r] for r in ws.iter_rows(values_only=True)]

def clean(v):
    if isinstance(v, datetime.datetime):
        return v.strftime('%Y-%m-%d')
    if isinstance(v, float):
        return round(v, 4)
    return '' if v is None else v

wb = openpyxl.load_workbook(weekly_xlsx, data_only=True)
overall = [[clean(c) for c in r] for r in rows(wb['整體'])]
platforms = [[clean(c) for c in r] for r in rows(wb['各平台'])]
detail_all = [[clean(c) for c in r] for r in rows(wb['素材明細'])]
hdr = detail_all[0]
keep = ['平台', '素材', '標籤', '建議', '數據依據與條件', '花費', '購買數', '購買金額', 'CPA', 'ROAS', 'CTR', '上週 ROAS', '好友加入數']
idx = [hdr.index(k) for k in keep]
detail = [keep] + [[r[i] for i in idx] for r in detail_all[1:]]
notes = [[clean(c) for c in r] for r in rows(wb['資料說明'])]
ref = [[clean(c) for c in r] for r in rows(wb['本週至今參考'])]
# 新增素材建議（R28）：主管摘要「■ 新增素材建議」底下每一條「・」；lumi 00 回寫 Google 投廣週報要用
creative_ideas, on = [], False
for r in rows(wb['主管摘要']):
    s = str(r[0] or '').strip()
    if s.startswith('■'):
        on = '新增素材建議' in s
    elif on and s.startswith('・'):
        creative_ideas.append([s[1:].strip()])

pw = openpyxl.load_workbook(plan_xlsx, data_only=True).worksheets[0]
prow = rows(pw)
ph = prow[0]
pkeep = ['編號', '優惠名稱', '優惠類型', '開始日', '結束日', '需優惠碼', '代碼／前綴', '每碼可用次數', '每會員限用次數', '可否與自動折扣併用', '審核狀態']
pidx = [ph.index(k) for k in pkeep]
plan = [pkeep + ['訂單使用次數（10/1–11/27）']]
codes = {}
for r in prow[1:]:
    if not r[0]:
        continue
    vals = [clean(r[i]) for i in pidx]
    plan.append(vals)
    if vals[5] == '是' and vals[6]:
        codes[vals[6]] = 0

with open(orders_csv, encoding='utf-8-sig') as f:
    for o in csv.DictReader(f):
        c = (o['優惠代碼'] or '').strip()
        if c in codes:
            codes[c] += 1
for p in plan[1:]:
    p.append(codes.get(p[6], '') if p[5] == '是' else '')

json.dump({'overall': overall, 'platforms': platforms, 'detail': detail, 'notes': notes,
           'ref': ref, 'creativeIdeas': creative_ideas, 'plan': plan, 'week': '11/16–11/22', 'prevWeek': '11/09–11/15',
           'dataUntil': '2026-11-27'}, open(out_json, 'w', encoding='utf-8'), ensure_ascii=False)
print('detail rows', len(detail) - 1, 'plan rows', len(plan) - 1, 'codes', codes)
