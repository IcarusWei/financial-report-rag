"""槽位化事实抽取单测（技术 Spec 4.4 / TDD 清单：单测·事实）。

验收断言：
1. 正文句子 → facts 行：metric / period / standard / currency / value / quote / page_no；
2. 期间正则覆盖 2025Q1 / 1Q25 / 2024 年度；
3. 指引区间拆为上限/下限两条 fact；
4. 表格单元格行（继承表级单位）→ fact，value 用 numeric；
5. confidence<0.6 的 fact 不参与派生计算（守 R6）。
"""
from rag.ingest.facts import extract_facts_from_text, fact_from_table_row


def test_margin_from_minutes_page7():
    """TDD 清单样例：纪要第 7 页 → 毛利率=22.5、period=2025Q1、standard=IFRS。"""
    text = "一季度毛利率为22.5%，环比下降0.1个百分点。本季度按照国际财务报告准则编制，美元报表。"
    facts = extract_facts_from_text(text, doc_id="jyd", page_no=7,
                                    standard="IFRS", currency="USD")
    m = [f for f in facts if f["metric"] == "毛利率"]
    assert m, "必须抽到毛利率"
    f = m[0]
    assert f["value"] == 22.5
    assert f["period"] == "2025Q1"
    assert f["standard"] == "IFRS"
    assert f["currency"] == "USD"
    assert f["unit"] == "%"
    assert "22.5" in f["quote"]                # quote 保留原文片段供回查


def test_period_variants_normalized():
    """1Q25 / 25Q1 / 2025 年第一季度 归一到 2025Q1。"""
    for text in ("1Q25毛利率为22.5%", "25Q1毛利率为22.5%", "2025 年第一季度毛利率为22.5%"):
        facts = extract_facts_from_text(text, doc_id="d", page_no=1,
                                        standard="IFRS", currency="USD")
        assert facts and facts[0]["period"] == "2025Q1"


def test_guidance_range_split_low_high():
    """指引区间拆为上下限两条 fact（差异检测按 (metric, period) 聚合的前提）。"""
    text = "公司指引二季度毛利率为19%到21%。"
    facts = extract_facts_from_text(text, doc_id="gx", page_no=1,
                                    standard="IFRS", currency="USD")
    metrics = {f["metric"] for f in facts}
    assert "毛利率指引下限" in metrics and "毛利率指引上限" in metrics
    values = {f["value"] for f in facts}
    assert {19.0, 21.0} <= values


def test_table_row_with_table_level_unit():
    """表格单元格行 → fact：继承表级单位（百万美元），value 去千分位。"""
    row = {"metric_cell": "主营收入", "period": "2024A", "value": "8,030",
           "unit": "百万美元", "page_no": 1}
    f = fact_from_table_row(row, doc_id="gd", standard="IFRS", currency="USD")
    assert f["metric"] == "营收"
    assert f["value"] == 8030
    assert f["unit"] == "百万美元"
    assert f["period"] == "2024A"


def test_low_confidence_not_used_in_derivation():
    """confidence < 0.6 的 fact 不参与派生计算（R6）。"""
    from rag.ingest.facts import usable_for_derivation
    assert usable_for_derivation({"confidence": 0.5}) is False
    assert usable_for_derivation({"confidence": 1.0}) is True
