# -*- coding: utf-8 -*-
"""金标准 facts 种子：从 9 份 PDF 原文中人工核验的引用（quote 逐字来自原文）。

用途：
1. 作为 facts 表的"人工定基线"（技术 Spec 4.4：人工抽检定基线）；
2. 供集成验收测试（9 个 BDD 场景）与金标集评测使用。

每个条目：(doc_key, quote, metric, period, standard, currency, value, unit)
doc_key 对应 CURATED_DOCS 的键；页码在运行时按 quote 在页文本中定位。
value 为 None 表示纯表述型 fact（用于表述加强/时效检测，无数值）。
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# 文档元数据（与 parse_metadata 识别结果一致，publish_date 人工核验自首页）
CURATED_DOCS = {
    "annual": {"doc_id": "【财报】中芯国际：中芯国际2024年年度报告",
               "doc_type": "annual_report", "publish_date": "2025-03-27",
               "standard": "CAS", "currency": "CNY"},
    "jyd": {"doc_id": "中芯国际机构调研纪要",
            "doc_type": "minutes", "publish_date": "2025-05-09",
            "standard": "IFRS", "currency": "USD"},
    "gd": {"doc_id": "【光大证券】中芯国际2025年一季度业绩点评：1Q突发生产问题，2Q业绩有望筑底，自主可控趋势不改",
           "doc_type": "research_note", "publish_date": "2025-05-11",
           "standard": "IFRS", "currency": "USD"},
    "xz": {"doc_id": "【兴证国际】季度盈利低于预期，看好国产芯片长期空间",
           "doc_type": "research_note", "publish_date": "2025-05-12",
           "standard": "IFRS", "currency": "USD"},
    "gx": {"doc_id": "【国信证券】工业与汽车触底反弹，良率影响短期营收",
           "doc_type": "research_note", "publish_date": "2025-05-11",
           "standard": "IFRS", "currency": "USD"},
    "sh": {"doc_id": "【上海证券】中芯国际深度研究报告：晶圆制造龙头，领航国产芯片新征程",
           "doc_type": "research_note", "publish_date": "2025-04-21",
           "standard": "CAS", "currency": "CNY"},
    "zy": {"doc_id": "【中原证券】产能利用率显著提升，持续推进工艺迭代升级——中芯国际(688981)季报点评",
           "doc_type": "research_note", "publish_date": "2025-05-16",
           "standard": "CAS", "currency": "CNY"},
    "df": {"doc_id": "【东方证券】产能利用率提升，持续推进工艺迭代和产品性能升级",
           "doc_type": "research_note", "publish_date": "2025-05-09",
           "standard": "CAS", "currency": "CNY"},
    "ht": {"doc_id": "【华泰证券】中芯国际（688981）：上调港股目标价到63港币，看好DeepSeek推动代工需求强劲增长",
           "doc_type": "research_note", "publish_date": "2025-02-15",
           "standard": "IFRS", "currency": "USD"},
}

# (doc_key, quote, metric, period, value, unit)
CURATED_FACTS = [
    # ── 调研纪要（公司原文，一手来源）──
    ("jyd", "毛利率为22.5%环比下降0.1个百分点", "毛利率", "2025Q1", 22.5, "%"),
    ("jyd", "销售收入为22.47亿美元环比增长1.8%", "营收", "2025Q1", 22.47, "亿美元"),
    ("jyd", "产能利用率为89.6%,环比增长了4.1个百分点", "产能利用率", "2025Q1", 89.6, "%"),
    ("jyd", "环比增长了4.1个百分点", "产能利用率环比变动", "2025Q1", 4.1, "个百分点"),
    ("jyd", "率指引为18%到20%", "毛利率指引下限", "2025Q2", 18.0, "%"),
    ("jyd", "率指引为18%到20%", "毛利率指引上限", "2025Q2", 20.0, "%"),
    ("jyd", "产生的影响会延续到三到五个月", "生产事件影响", "2025Q1", None, ""),
    ("jyd", "也不能够说,什么时候就所有的东西都全清掉", "生产事件影响", "2025Q1", None, ""),
    ("jyd", "2025年,公司预计资本支出规模与上一年基本持平", "资本开支计划", "2025A", None, ""),
    # ── 光大证券（二手转述：表述加强 + 1Q 指引区间错配）──
    ("gd", "3Q相关问题将得到", "生产事件影响", "2025Q1", None, ""),
    ("gd", "18~20%指引区间的上限", "毛利率指引下限", "2025Q1", 18.0, "%"),
    ("gd", "18~20%指引区间的上限", "毛利率指引上限", "2025Q1", 20.0, "%"),
    ("gd", "25-26 年归母净利润预测为7.9/9.9 亿美元", "归母净利", "2025A", 7.9, "亿美元"),
    ("gd", "25-26 年归母净利润预测为53.1/68.4 亿人民币", "归母净利", "2025A", 53.1, "亿人民币"),
    # ── 兴证国际 ──
    ("xz", "高于指引为19%-21%", "毛利率指引下限", "2025Q1", 19.0, "%"),
    ("xz", "高于指引为19%-21%", "毛利率指引上限", "2025Q1", 21.0, "%"),
    ("xz", "收入22.47 亿美元", "营收", "2025Q1", 22.47, "亿美元"),
    ("xz", "2025 资本开支计划维持，生产事件影响预计延续到Q3", "资本开支计划", "2025A", None, ""),
    ("xz", "447", "归母净利", "2025A", 4.47, "亿美元"),
    # ── 国信证券 ──
    ("gx", "超指引(19%-21%)上限", "毛利率指引下限", "2025Q1", 19.0, "%"),
    ("gx", "超指引(19%-21%)上限", "毛利率指引上限", "2025Q1", 21.0, "%"),
    ("gx", "毛利率为18%-20%", "毛利率指引下限", "2025Q2", 18.0, "%"),
    ("gx", "毛利率为18%-20%", "毛利率指引上限", "2025Q2", 20.0, "%"),
    ("gx", "归母净利润为1.09 亿美元", "归母净利", "2025Q1", 1.09, "亿美元"),
    ("gx", "至89.6%(YoY +8.8pct，QoQ +4.1pct)", "产能利用率", "2025Q1", 89.6, "%"),
    ("gx", "578", "归母净利", "2025A", 5.78, "亿美元"),
    # ── 上海证券（首次覆盖，A 股准则、人民币）──
    ("sh", "5682", "归母净利", "2025A", 56.82, "亿人民币"),
    # ── 中原证券（A 股准则口径：23.10% / 163.01 亿元）──
    ("zy", "公司25Q1 毛利率为23.10%", "毛利率", "2025Q1", 23.10, "%"),
    ("zy", "营收163.01 亿元", "营收", "2025Q1", 163.01, "亿元"),
    ("zy", "归母净利润13.56 亿", "归母净利", "2025Q1", 13.56, "亿元"),
    ("zy", "产能利用率为89.6%，环比提升4.1%", "产能利用率", "2025Q1", 89.6, "%"),
    # ── 东方证券 ──
    ("df", "25-27 年归母净利润分别为56.1/68.0/78.7 亿元", "归母净利", "2025A", 56.1, "亿人民币"),
    # ── 华泰证券（2025-02-15，较早文档，R3 时效样例）──
    ("ht", "公司预计资本开支将与2024 年持平", "资本开支计划", "2025A", None, ""),
    ("ht", "中芯国际资本开支73.3 亿美元", "资本开支", "2024A", 73.3, "亿美元"),
    # ── 2024 年报（A 股准则实际值）──
    ("annual", "全年销售收入为人民币578 亿", "营收", "2024A", 578.0, "亿元人民币"),
]


def _norm(s: str) -> str:
    """页文本匹配归一：去空白差异（PDF 提取常见空格/换行不稳定）。"""
    return re.sub(r"\s+", "", s or "")


def locate_page(pages: list, quote: str) -> int:
    """在解析出的页列表中定位 quote 所在 PDF 页码；找不到返回 0。"""
    q = _norm(quote)
    for p in pages:
        if q and q in _norm(p["text"]):
            return p["page_no"]
    return 0


def build_curated_facts(parsed_by_key: dict) -> list:
    """生成 curated facts（带定位页码与原文 quote）。quote 定位失败的条目跳过并告警。"""
    facts = []
    for key, quote, metric, period, value, unit in CURATED_FACTS:
        meta = CURATED_DOCS[key]
        parsed = parsed_by_key.get(key)
        if parsed is None:
            print(f"[WARN] 未解析到文档 {key}", file=sys.stderr)
            continue
        page_no = locate_page(parsed["pages"], quote)
        if not page_no:
            print(f"[WARN] quote 未定位到页码: {key} | {quote[:30]}", file=sys.stderr)
            continue
        facts.append({
            "doc_id": meta["doc_id"], "page_no": page_no, "metric": metric,
            "period": period, "entity": "中芯国际", "standard": meta["standard"],
            "currency": meta["currency"], "value": value, "unit": unit,
            "quote": quote, "confidence": 1.0, "doc_type": meta["doc_type"],
        })
    return facts


DOC_DATES = {m["doc_id"]: m["publish_date"] for m in CURATED_DOCS.values()}
DOC_TYPES = {m["doc_id"]: m["doc_type"] for m in CURATED_DOCS.values()}
