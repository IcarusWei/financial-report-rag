"""差异检测与采信打分（技术 Spec 7 / 产品 Spec 4.2、R7）。

输入：同一 (metric, period) 下的 ≥2 条 fact。分类规则：
- 口径不同（standard/currency 不同）→ 不比较、并列（R2 优先于 R7）；
- 数值冲突（口径相同、值差 >1%）→ 按采信分排序，首位为建议值；
- 表述加强（一手模态词、二手确定词）→ 采信一手，二手标"券商判断"。

采信分 = 来源权重（公告3.0 / 纪要2.5 / 研报1.0）+ 0.5 ×（同值来源数 − 1）。
"""
SOURCE_WEIGHT = {"annual_report": 3.0, "minutes": 2.5, "research_note": 1.0}

# 表述加强判定词表（技术 Spec 7）
_HEDGE_WORDS = ("可能", "预计", "不能确定", "不能说", "逐步", "或", "影响会延续", "三到五")
_CERTAIN_WORDS = ("将", "已", "有效", "确定", "解决")


def credit_score(doc_type: str, same_value_sources: int = 1) -> float:
    """采信分 = 来源权重 + 0.5 ×（同值来源数 − 1）。"""
    return SOURCE_WEIGHT.get(doc_type, 1.0) + 0.5 * (same_value_sources - 1)


def _is_hedge(quote: str) -> bool:
    return any(w in quote for w in _HEDGE_WORDS)


def _is_certain(quote: str) -> bool:
    return any(w in quote for w in _CERTAIN_WORDS)


def conflict_detect(rows: list) -> list:
    """对 fact 行按 (metric, period) 聚合后逐组做差异分类。

    返回冲突列表；无冲突返回 []。
    """
    if len(rows) < 2:
        return []
    groups = {}
    for r in rows:
        groups.setdefault((r.get("metric"), r.get("period")), []).append(r)
    conflicts = []
    for key in groups:  # 按 (metric, period) 分组，组内独立判定
        c = _detect_group(groups[key])
        if c:
            conflicts.extend(c)
    return conflicts


def _detect_group(rows: list) -> list:
    """单组（同一 metric + period）的差异判定。"""
    if len(rows) < 2:
        return []

    # R2 优先：口径不同 → 不比较、并列
    if len({r.get("standard") for r in rows}) > 1 or len({r.get("currency") for r in rows}) > 1:
        return [{
            "type": "口径不同",
            "preferred": None,                      # 不取舍
            "others": [_row_view(r) for r in rows],
            "hint": "两套口径不可直接比较，已并列呈现（R2），未取平均。",
        }]

    valued = [r for r in rows if r.get("value") is not None]
    # 数值冲突：同口径、多值、值差 >1%
    if len(valued) >= 2:
        values = [float(r["value"]) for r in valued]
        if (max(values) - min(values)) / max(abs(max(values)), 1e-9) > 0.01:
            same_src = {}
            for r in valued:
                same_src[float(r["value"])] = same_src.get(float(r["value"]), 0) + 1
            scored = []
            for r in valued:
                s = credit_score(r.get("doc_type", "research_note"),
                                 same_value_sources=same_src[float(r["value"])])
                scored.append((s, r))
            scored.sort(key=lambda x: -x[0])
            preferred = scored[0][1]
            pref_val = float(preferred["value"])
            # others 只保留与首选值不同的来源（一行一机构，避免重复占行）
            others = [_row_view(r) for r in valued if float(r["value"]) != pref_val]
            return [{
                "type": "数值冲突",
                "preferred": _row_view(preferred),
                "others": others,
                "hint": (f"多源不一致：优先采信 {preferred.get('doc_id')}（采信分更高，"
                         f"公司原文 > 多源一致 > 单源转述）；请核对其他文档是否季度错配"
                         f"（引用区间与 2Q25 指引一致时，疑为季度错配）。"),
            }]

    # 表述加强：一手（来源权重高）用模态词，二手用确定词
    ranked = sorted(rows, key=lambda r: -SOURCE_WEIGHT.get(r.get("doc_type", "research_note"), 1.0))
    for i, first in enumerate(ranked):
        for second in ranked[i + 1:]:
            if _is_hedge(first.get("quote", "")) and _is_certain(second.get("quote", "")) \
                    and SOURCE_WEIGHT.get(first.get("doc_type", ""), 1.0) > SOURCE_WEIGHT.get(second.get("doc_type", ""), 1.0):
                other = _row_view(second)
                other["tag"] = "券商判断，确定性被加强，非公司口径"
                return [{
                    "type": "表述加强",
                    "preferred": _row_view(first),
                    "others": [other],
                    "hint": "一手为公司原文（模态表述），二手券商表述被加强；采信一手。",
                }]
    return []


def _row_view(row: dict) -> dict:
    """冲突面板行视图：保留可核验字段（文档、页码、原文）。"""
    keys = ("doc_id", "page_no", "metric", "period", "standard", "currency",
            "value", "unit", "quote", "doc_type")
    out = {k: row.get(k) for k in keys if k in row}
    if "value" not in out and "value" in row:
        out["value"] = row["value"]
    return out
