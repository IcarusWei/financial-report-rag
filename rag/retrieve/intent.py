"""意图/槽位解析（技术 Spec 5 步骤①、TDD 3 步骤1–2）。

输出 {intent, metric, period, entity, reason?, short_circuit}；
intent ∈ lookup / compare / explain / refuse。
越界意图（投资建议、语料外期间）直接短路，不走检索与生成（R5）。
"""
import re

from rag.ingest.facts import normalize_period  # 复用期间归一

# 指标词典：正则 → 规范指标名（与 ingest.facts 保持一致）
_METRIC_PATTERNS = [
    (re.compile(r"毛利率"), "毛利率"),
    (re.compile(r"归母净利(?:润)?|净利(?:润)?"), "归母净利"),
    (re.compile(r"(?:营业|主营)?(?:收入|营收)"), "营收"),
    (re.compile(r"产能利用率"), "产能利用率"),
    (re.compile(r"(?:平均售价|ASP)"), "ASP"),
    (re.compile(r"出货(?:量|金额)?|付运(?:量|金额)?"), "出货量"),
    (re.compile(r"资本(?:开|支)出?"), "资本开支"),
    # 生产事件类（纪要一手表述 vs 券商二手表述，R7 表述加强的高频场景）
    (re.compile(r"生产事件|良率|什么时候解决|何时解决|什么时候能解决|影响(?:会)?持续|影响多久|持续多久"), "生产事件影响"),
]

# 越界意图：投资建议 / 买卖判断
_REFUSE_PATTERNS = re.compile(
    r"(能不能|该不该|可以买|要不要|建议|推荐|买入|卖出|加仓|减仓|持仓|止盈|止损|抄底|梭哈)")

# 对比意图：跨机构观点对比
_COMPARE_PATTERNS = re.compile(r"(各家|对比|分歧|不同机构|各机构|比较|分别|每家|几家)")

# 语料边界（产品 Spec：覆盖 2024A–2025Q1，截止 2025-05）
_CORPUS_LAST_YEAR = 2025


def parse_intent(question: str) -> dict:
    """规则版意图解析；覆盖率不够再上小分类模型（TDD 8 未决）。"""
    result = {"intent": "explain", "metric": None, "period": None,
              "entity": "中芯国际", "short_circuit": False, "reason": None}

    # 1. 越界期间：语料截止 2025-05，之后期间一律拒答（R5）
    out_of_corpus = re.search(r"(20\d{2})", question)
    period_probe = normalize_period(question)
    year = int(out_of_corpus.group(1)) if out_of_corpus else 0
    if year > _CORPUS_LAST_YEAR or period_probe in ("2025Q3", "2025Q4"):
        result.update(intent="refuse", short_circuit=True,
                      reason=f"语料截止于 2025 年 5 月，不含该期间（{period_probe or year}）数据，无法回答也不做估算。")
        return result

    # 2. 投资建议类 → refuse
    if _REFUSE_PATTERNS.search(question):
        result.update(intent="refuse", short_circuit=True,
                      reason="投资建议类问题不在回答范围内。可呈现语料中的评级分布与目标价区间（标注来源与日期），以上为公开研报观点，不构成投资建议。")
        return result

    # 3. 指标与期间识别
    for pat, name in _METRIC_PATTERNS:
        if pat.search(question):
            result["metric"] = name
            break
    result["period"] = normalize_period(question)

    # 4. 对比意图：涉及"各家/分歧" → compare
    if _COMPARE_PATTERNS.search(question):
        result["intent"] = "compare"
        if result["period"] is None:
            result["period"] = "2025A"   # 盈利预测对比默认年度
        if result["metric"] is None:
            result["metric"] = "归母净利"  # 机构预测对比默认指标
        return result

    # 5. 指标 + 期间齐备 → lookup；否则 explain（走全文检索）
    if result["metric"] and result["period"]:
        result["intent"] = "lookup"
    return result
