# -*- coding: utf-8 -*-
"""分析评测失败样本（调试用）。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

rows = [json.loads(l) for l in Path("eval_out/report.json").read_text(encoding="utf-8").splitlines() if l.strip()]

def _nums(text):
    import re
    return [float(x.replace(",", "")) for x in re.findall(r"\d+(?:\.\d+)?", (text or "").replace(",", ""))]

fails = {"value": [], "dual_standard": [], "conflict": [], "refusal": []}
for r in rows:
    t, pred, exp = r["expect_type"], r["pred"], r["expect"]
    ok = None
    if t == "value":
        ok = any(abs(n - float(exp)) / max(abs(float(exp)), 1e-9) <= 0.005 for n in _nums(pred.get("answer", "")))
    elif t == "dual_standard":
        ans = pred.get("answer", "") or ""
        exps = exp if isinstance(exp, list) else [exp]
        ok = all(str(e) in ans for e in exps)
    elif t == "refusal":
        ok = bool(pred.get("refusal"))
    else:
        ok = any(c.get("type") == exp for c in pred.get("conflicts") or [])
    if not ok:
        fails[t].append(r)

for t, fs in fails.items():
    print(f"\n===== {t}: {len(fs)} fails =====")
    for r in fs[:6]:
        ans = (r["pred"].get("answer") or "")[:80].replace("\n", " ")
        refs = r["pred"].get("refusal") or ""
        cs = [c.get("type") for c in r["pred"].get("conflicts") or []]
        print(f"Q: {r['question'][:40]} | expect={str(r['expect'])[:20]}")
        print(f"   ans={ans} | refusal={refs[:30]} | conflicts={cs}")
