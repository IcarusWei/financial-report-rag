"""三道闸门单测（技术 Spec 第 6 节 / TDD 文档 4.4）。

验收断言：
1. 闸门1：无引用 claim 直接删除；
2. 闸门2：quote 与页文本模糊匹配 <0.9 → 标 unverified，整答降级 partial；
3. 闸门3：claim 中数字须在页文本或 facts 中同值命中（容差 0.5%），不过则改写为"未在语料中找到可核验出处"；
4. 引用页不存在 → 标 unverified，不抛错。
"""
from rag.answer.gates import run_gates, extract_numbers, number_hit


def _claim(text, citations=None):
    return {"text": text, "citations": citations or []}


# ---------- 闸门 1：无引用即丢弃 ----------

def test_gate1_drops_claim_without_citation():
    claims = [_claim("毛利率为22.5%", citations=[]), _claim("x", None)]
    claims, verified, _ = run_gates(claims, pages={}, facts=[])
    assert claims == []
    assert verified == "partial"


# ---------- 闸门 2：引用回查 ----------

PAGES = {
    ("jyd", 7): "一季度毛利率为22.5%，环比下降0.1个百分点。",
}


def test_gate2_quote_matches_pass():
    claims = [_claim("一季度毛利率为22.5%", citations=[
        {"doc_id": "jyd", "page_no": 7, "quote": "毛利率为22.5%"}])]
    claims, verified, _ = run_gates(claims, pages=PAGES, facts=[])
    assert len(claims) == 1
    assert verified == "full"
    assert not claims[0].get("unverified")


def test_gate2_quote_mismatch_marks_unverified():
    """quote 匹配 <0.9 → unverified，整答 partial（BDD 场景：引用不可核验时降级）。"""
    claims = [_claim("毛利率为22.5%", citations=[
        {"doc_id": "jyd", "page_no": 7, "quote": "完全无关的引文内容哈哈哈"}])]
    claims, verified, _ = run_gates(claims, pages=PAGES, facts=[])
    assert claims[0]["unverified"] is True
    assert verified == "partial"


def test_gate2_citation_page_missing_unverified_not_raise():
    """引用页不存在：标 unverified，不抛异常。"""
    claims = [_claim("毛利率为22.5%", citations=[
        {"doc_id": "none", "page_no": 999, "quote": "毛利率为22.5%"}])]
    claims, verified, _ = run_gates(claims, pages=PAGES, facts=[])
    assert claims[0]["unverified"] is True
    assert verified == "partial"


# ---------- 闸门 3：数值校验 ----------

def test_extract_numbers():
    """从文本抽取数字（含小数、千分位、百分号）。"""
    assert extract_numbers("毛利率为22.5%，收入163.01亿元，营收1,630百万") == [22.5, 163.01, 1630]


def test_number_hit_page_text_exact():
    assert number_hit(22.5, "一季度毛利率为22.5%。", facts=[], tol=0.005) is True


def test_number_hit_facts_tolerance():
    """facts 表容差 0.5% 内命中。"""
    facts = [{"metric": "毛利率", "value": 22.47}]
    assert number_hit(22.5, "页文本没有这个数", facts=facts, tol=0.005) is True


def test_number_miss_outside_tolerance():
    """改写为 21.5 → 不在容差内 → 不通过。"""
    facts = [{"metric": "毛利率", "value": 22.5}]
    assert number_hit(21.5, "无原文数字", facts=facts, tol=0.005) is False


def test_gate3_number_miss_rewrites_claim():
    """闸门3 不过且重生成仍失败 → 该句改为"未在语料中找到可核验出处"。"""
    pages = {("jyd", 7): "一季度毛利率为22.5%，环比下降0.1个百分点。"}
    claims = [_claim("毛利率为88.8%（编造值）", citations=[
        {"doc_id": "jyd", "page_no": 7, "quote": "毛利率为22.5%"}])]
    claims, verified, _ = run_gates(claims, pages=pages, facts=[],
                                    regenerate=lambda c: c)  # 重生成桩：原样返回
    assert claims[0]["text"] == "未在语料中找到可核验出处"
    assert verified == "partial"


def test_gate3_derived_number_with_facts_hit_passes():
    """派生数值（环比 4.1 个百分点）在 facts 中同值命中 → 通过。"""
    pages = {("jyd", 7): "产能利用率89.6%。"}
    facts = [{"metric": "产能利用率环比变动", "value": 4.1}]
    claims = [_claim("产能利用率89.6%，环比提升4.1个百分点", citations=[
        {"doc_id": "jyd", "page_no": 7, "quote": "产能利用率89.6%"}])]
    claims, verified, _ = run_gates(claims, pages=pages, facts=facts)
    assert verified == "full"
