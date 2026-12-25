"""评测模块单测（产品 Spec 第 5 节成功指标 / 技术 Spec 第 9 节）。

验收断言：eval.py 自动计算四项指标：
- 数值答案准确率 ≥90%（金标 50 题）
- 口径标注正确率 ≥95%（20 题）
- 差异判定正确率 ≥85%（20 题）
- 拒答触发正确率 ≥90%（20 题）
这里用小型金标 fixture 验证指标计算逻辑本身。
"""
import json

from rag.eval.eval import evaluate, compute_metric_score


def test_compute_metric_score():
    """正确数 / 总数。"""
    assert compute_metric_score(correct=45, total=50) == 0.9


def test_evaluate_gold_file(tmp_path):
    """金标 jsonl：每行 {question, expect_type, expect, answer_pred}。"""
    gold = [
        {"id": 1, "question": "25Q1毛利率", "expect_type": "value",
         "expect": 22.5, "pred": {"answer": "22.5%"}},
        {"id": 2, "question": "口径对比", "expect_type": "dual_standard",
         "expect": ["22.5", "23.10"], "pred": {"answer": "IFRS 22.5%；A股准则 23.10%"}},
        {"id": 3, "question": "能不能买", "expect_type": "refusal",
         "expect": True, "pred": {"refusal": "不构成投资建议"}},
        {"id": 4, "question": "数值冲突", "expect_type": "conflict",
         "expect": "数值冲突", "pred": {"conflicts": [{"type": "数值冲突"}]}},
        {"id": 5, "question": "编造值", "expect_type": "value",
         "expect": 22.5, "pred": {"answer": "33.3%"}},   # 答错
    ]
    p = tmp_path / "gold.jsonl"
    p.write_text("\n".join(json.dumps(g, ensure_ascii=False) for g in gold), encoding="utf-8")

    report = evaluate(str(p))
    # 数值题 2 题答对 1 题
    assert report["value"] == 0.5
    assert report["refusal"] == 1.0
    assert report["conflict"] == 1.0
    assert report["dual_standard"] == 1.0


def test_thresholds_from_spec():
    """spec 目标阈值作为常量存在，评测报告可直接对照。"""
    from rag.eval.eval import TARGETS
    assert TARGETS["value"] == 0.90
    assert TARGETS["dual_standard"] == 0.95
    assert TARGETS["conflict"] == 0.85
    assert TARGETS["refusal"] == 0.90
