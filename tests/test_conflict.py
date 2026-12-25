"""差异检测单测（技术 Spec 4.3 / TDD 文档 4.3 的两个已验证样例 + 分类规则）。

验收断言（产品 Spec R7、4.2）：
1. 毛利率指引 19–21%（2 源）vs 18–20%（1 源）→ 判"数值冲突"，首选 19–21；
2. "3–5 个月"（纪要）vs "3Q 有效解决"（光大）→ 判"表述加强"，首选纪要；
3. IFRS 与 A 股口径 → 判"口径不同"，不比较、并列（R2 优先于 R7）；
4. 采信分 = 来源权重 + 0.5×(同值来源数-1)，公告 > 纪要 > 研报。
"""
from rag.answer.conflict import conflict_detect, credit_score


def _fact(metric, period, value, doc_type="research_note", currency="USD",
          standard="IFRS", quote="", doc_id="d", page_no=1):
    """构造 facts 表行（与 TDD 数据模型字段一致）。"""
    return {
        "doc_id": doc_id, "page_no": page_no, "metric": metric, "period": period,
        "entity": "中芯国际", "standard": standard, "currency": currency,
        "value": value, "unit": "%", "quote": quote, "confidence": 1.0,
        "doc_type": doc_type,
    }


def test_credit_score_formula():
    """采信分：来源权重 + 0.5×(同值来源数−1)；公告3.0 纪要2.5 研报1.0。"""
    assert credit_score("annual_report", same_value_sources=1) == 3.0
    assert credit_score("minutes", same_value_sources=2) == 2.5 + 0.5
    assert credit_score("research_note", same_value_sources=1) == 1.0


def test_numeric_conflict_two_vs_one_source():
    """样例1：19–21（国信、兴证 2 源）vs 18–20（光大 1 源）→ 数值冲突，首选 19–21。"""
    rows = [
        _fact("毛利率指引下限", "2025Q2", 19.0, doc_id="gx", quote="19%-21%"),
        _fact("毛利率指引下限", "2025Q2", 18.0, doc_id="gd", quote="18%-20%"),
        _fact("毛利率指引下限", "2025Q2", 19.0, doc_id="xz", quote="19%-21%"),
        _fact("毛利率指引上限", "2025Q2", 21.0, doc_id="gx", quote="19%-21%"),
        _fact("毛利率指引上限", "2025Q2", 20.0, doc_id="gd", quote="18%-20%"),
        _fact("毛利率指引上限", "2025Q2", 21.0, doc_id="xz", quote="19%-21%"),
    ]
    conflicts = conflict_detect(rows)
    assert conflicts, "多值必须产出冲突，不得静默择一（R7）"
    c = conflicts[0]
    assert c["type"] == "数值冲突"
    assert c["preferred"]["value"] == 19.0
    assert {o["doc_id"] for o in c["others"]} == {"gd"}
    assert "季度错配" in c["hint"] or c.get("hint") is not None


def test_expression_strengthening():
    """样例2：纪要"3–5 个月"（模态词）vs 光大"3Q 将得到有效解决"（确定词）→ 表述加强。"""
    rows = [
        _fact("生产事件影响", "2025Q1", value=None, doc_type="minutes",
              doc_id="jyd", quote="影响会延续三到五个月，不能说我什么时候就所有的东西就全清掉"),
        _fact("生产事件影响", "2025Q1", value=None, doc_type="research_note",
              doc_id="gd", quote="3Q 相关问题将得到有效解决"),
    ]
    conflicts = conflict_detect(rows)
    assert conflicts
    c = conflicts[0]
    assert c["type"] == "表述加强"
    assert c["preferred"]["doc_id"] == "jyd"          # 采信一手（纪要）
    assert c["others"][0]["doc_id"] == "gd"
    assert "券商判断" in c["others"][0]["tag"]


def test_standard_difference_wins_over_value_conflict():
    """口径不同（R2 优先）：IFRS 22.5 vs A 股准则 23.10 → 并列，不判数值冲突。"""
    rows = [
        _fact("毛利率", "2025Q1", 22.5, standard="IFRS", currency="USD",
              doc_id="jyd", quote="毛利率为22.5%"),
        _fact("毛利率", "2025Q1", 23.10, standard="CAS", currency="CNY",
              doc_id="zq", quote="毛利率23.10%"),
    ]
    conflicts = conflict_detect(rows)
    assert conflicts[0]["type"] == "口径不同"
    assert conflicts[0]["preferred"] is None           # 不取舍


def test_same_value_no_conflict():
    """同值多源不产出冲突。"""
    rows = [
        _fact("毛利率", "2025Q1", 22.5, doc_id="a"),
        _fact("毛利率", "2025Q1", 22.5, doc_id="b"),
    ]
    assert conflict_detect(rows) == []


def test_below_tolerance_no_conflict():
    """值差 ≤1% 视为一致（容差内），不判数值冲突。"""
    rows = [
        _fact("毛利率", "2025Q1", 22.5, doc_id="a"),
        _fact("毛利率", "2025Q1", 22.6, doc_id="b"),
    ]
    assert conflict_detect(rows) == []
