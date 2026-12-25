# -*- coding: utf-8 -*-
"""评测运行器：跑金标集 → 逐题生成 pred → 计算四项指标（技术 Spec 第 9 节）。

用法：python -m rag.eval.run_eval [--gold rag/eval/gold.jsonl] [--out eval_out/report.json]
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", default="rag/eval/gold.jsonl")
    ap.add_argument("--out", default="eval_out/report.json")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 题（调试）")
    args = ap.parse_args()

    from rag.db import load_all
    from rag.answer.generate import Generator, DeepSeekLLM
    from rag.api.main import _PgRetriever
    from rag.retrieve.hybrid import hybrid_recall
    from rag.orchestrator import Orchestrator
    from rag.ingest.seed_facts import DOC_DATES, DOC_TYPES
    from rag.eval.eval import evaluate

    facts, pages, chunk_store = load_all()
    orch = Orchestrator(retriever=_PgRetriever(chunk_store, hybrid_recall),
                        generator=Generator(llm=DeepSeekLLM()),
                        facts=facts, pages=pages,
                        doc_dates=DOC_DATES, doc_types=DOC_TYPES)

    gold_path = Path(args.gold)
    items = [json.loads(l) for l in gold_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.limit:
        items = items[:args.limit]

    results = []
    t0 = time.time()
    for i, it in enumerate(items, 1):
        out = orch.ask(it["question"])
        pred = {"answer": out.get("answer", ""),
                "refusal": out.get("refusal"),
                "conflicts": out.get("conflicts") or []}
        results.append({**it, "pred": pred,
                        "verified": out.get("verified"),
                        "fallback": bool(out.get("fallback"))})
        if i % 10 == 0:
            print(f"  {i}/{len(items)} elapsed={time.time()-t0:.0f}s", flush=True)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in results),
                        encoding="utf-8")

    # 回答非空的题进入指标计算；拒答题由 refusal 判定
    report = evaluate(str(gold_path))
    # 用实际评测结果重算（results 里的 pred）
    from rag.eval.eval import TARGETS
    counters = {t: [0, 0] for t in TARGETS}
    for r in results:
        t = r["expect_type"]
        if t not in counters:
            continue
        counters[t][1] += 1
        pred = r["pred"]
        if t == "value":
            ok = any(abs(float(_n) - float(r["expect"])) / max(abs(float(r["expect"])), 1e-9) <= 0.005
                     for _n in _numbers(pred.get("answer", "")))
        elif t == "dual_standard":
            ans = pred.get("answer", "") or ""
            ok = all(str(e) in ans for e in (r["expect"] if isinstance(r["expect"], list) else [r["expect"]]))
        elif t == "refusal":
            ok = bool(pred.get("refusal"))
        else:  # conflict
            ok = any(c.get("type") == r["expect"] for c in pred.get("conflicts") or [])
        counters[t][0] += int(ok)
    report = {t: round(c / n, 4) if n else 0.0 for t, (c, n) in counters.items()}
    report["pass"] = {t: report[t] >= TARGETS[t] for t in TARGETS}
    report["n"] = len(results)
    report["elapsed_sec"] = round(time.time() - t0, 1)
    out_path.with_suffix(".summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


def _numbers(text):
    import re
    return re.findall(r"\d+(?:\.\d+)?", (text or "").replace(",", ""))


if __name__ == "__main__":
    main()
