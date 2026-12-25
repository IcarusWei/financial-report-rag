"""意图/槽位解析单测（技术 Spec 5 步骤①、TDD 3 步骤1–2）。

验收断言：
1. 输出 {intent, metric, period, entity}；intent ∈ lookup / compare / explain / refuse；
2. 投资建议类问题 → refuse（短路，不走检索）；
3. 语料外期间（2025-06 之后）→ refuse；
4. "各家/对比/分歧"意图 → compare；
5. 跨口径问题带出 metric 与 period 归一（2025Q1 / 1Q25 / 25Q1 同一期间）。
"""
import pytest

from rag.retrieve.intent import parse_intent, normalize_period


class TestNormalizePeriod:
    def test_variants(self):
        """常见写法归一到同一期间标签。"""
        assert normalize_period("2025Q1") == normalize_period("1Q25") == normalize_period("25Q1")
        assert normalize_period("2024年") == "2024A"

    def test_unknown_returns_none(self):
        assert normalize_period("随便什么") is None


class TestParseIntent:
    def test_lookup_metric_period(self):
        r = parse_intent("中芯国际 2025 年一季度毛利率是多少")
        assert r["intent"] == "lookup"
        assert r["metric"] == "毛利率"
        assert r["period"] == "2025Q1"
        assert r["entity"] == "中芯国际"

    def test_compare_cross_institution(self):
        """"各家/对比/分歧" → compare。"""
        for q in ("各家对中芯 2025 年归母净利的预测",
                  "对比不同机构对中芯国际 2025 年净利的预测",
                  "券商对中芯 2025 年净利润有什么分歧"):
            r = parse_intent(q)
            assert r["intent"] == "compare", q
            assert r["metric"] == "归母净利"
            assert r["period"] == "2025A"

    def test_refuse_investment_advice(self):
        """投资建议/买卖判断 → refuse，直接短路。"""
        for q in ("现在能不能买中芯国际", "中芯国际该不该卖出", "帮我推荐一只股票"):
            assert parse_intent(q)["intent"] == "refuse", q

    def test_refuse_out_of_corpus_period(self):
        """语料截止 2025-05，2026Q2 属语料外 → refuse。"""
        r = parse_intent("中芯国际 2026 年二季度营收多少")
        assert r["intent"] == "refuse"
        assert "语料" in r["reason"]

    def test_explain_fallback(self):
        """解析不出指标/期间 → explain（走全文检索）。"""
        r = parse_intent("折旧对毛利率的影响公司怎么看")
        assert r["intent"] == "explain"

    def test_refusal_short_circuit_flag(self):
        """refuse 意图带 short_circuit=True，编排层据此跳过检索与生成。"""
        r = parse_intent("现在能不能买中芯国际")
        assert r.get("short_circuit") is True
        r2 = parse_intent("2025Q1 毛利率")
        assert r2.get("short_circuit", False) is False
