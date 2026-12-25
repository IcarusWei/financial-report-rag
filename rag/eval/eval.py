"""评测脚本：自动计算产品 Spec 第 5 节的四项指标。

金标 jsonl 每行：
  {"id", "question", "expect_type": value|dual_standard|conflict|refusal,
   "expect": ..., "pred": {"answer"/"refusal"/"conflicts"}}

指标目标（产品 Spec）：
- 数值答案准确率 ≥90%；口径标注 ≥95%；差异判定 ≥85%；拒答触发 ≥90%。
"""
import json
import re

TARGETS = {
    "value": 0.90,          # 数值答案准确率
    "dual_standard": 0.95,  # 口径标注正确率
    "conflict": 0.85,       # 差异判定正确率
    "refusal": 0.90,        # 拒答触发正确率
}

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def compute_metric_score(correct: int, total: int) -> float:
    """正确数 / 总数；总数为 0 时返回 0。"""
    return round(correct / total, 4) if total else 0.0


def _value_correct(expect, answer: str, tol: float = 0.005) -> bool:
    """数值题：答案中任一数字与金标值差在容差内即正确。"""
    expect = float(expect)
    for m in _NUM_RE.finditer(answer or ""):
        v = float(m.group(0))
        if abs(v - expect) / max(abs(expect), 1e-9) <= tol:
            return True
    return False


def _judge(item: dict) -> bool:
    """按题型判定单题是否正确。"""
    t, expect, pred = item["expect_type"], item.get("expect"), item.get("pred") or {}
    if t == "value":
        return _value_correct(expect, pred.get("answer", ""))
    if t == "dual_standard":
        answer = pred.get("answer", "") or ""
        return all(str(e) in answer for e in (expect or []))
    if t == "refusal":
        return bool(expect) is bool(pred.get("refusal"))
    if t == "conflict":
        types = {c.get("type") for c in pred.get("conflicts") or []}
        return expect in types
    return False


def evaluate(gold_path: str) -> dict:
    """读金标 jsonl，输出 {题型: 正确率} 评测报告。"""
    counters = {t: [0, 0] for t in TARGETS}   # [correct, total]
    with open(gold_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            t = item["expect_type"]
            if t not in counters:
                continue
            counters[t][1] += 1
            if _judge(item):
                counters[t][0] += 1
    report = {t: compute_metric_score(c, n) for t, (c, n) in counters.items()}
    # 汇总达标情况
    report["pass"] = {t: report[t] >= TARGETS[t] for t in TARGETS}
    return report


def main(gold_path: str = None):  # CLI 入口：python -m rag.eval.eval
    import sys
    path = gold_path or (sys.argv[1] if len(sys.argv) > 1 else "rag/eval/gold.jsonl")
    report = evaluate(path)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
