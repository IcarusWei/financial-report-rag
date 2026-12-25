"""槽位化事实抽取（技术 Spec 4.4）。

指标词典 + 期间正则，把命中的正文句子与表格单元格写入 facts：
一行记录一个指标在一个期间的一个值（带口径、币种、页码、原文 quote）。
每条 fact 保留 quote 原文片段用于引用回查（R1 的根）。
"""
import re

from rag.config import CORPUS_CUTOFF

# 指标词典（技术 Spec 4.4）：正则 → 规范指标名
_METRIC_PATTERNS = [
    (re.compile(r"毛利率"), "毛利率"),
    (re.compile(r"归母净利(?:润)?|归属(?:于)?(?:母公司(?:股东)?的?)?净利(?:润)?|净利(?:润)?"), "归母净利"),
    (re.compile(r"(?:营业|主营)?(?:收入|营收)"), "营收"),
    (re.compile(r"产能利用率"), "产能利用率"),
    (re.compile(r"(?:平均售价|ASP)"), "ASP"),
    (re.compile(r"出货(?:量|金额)?|付运(?:量|金额)?"), "出货量"),
    (re.compile(r"资本(?:开|支)出?"), "资本开支"),
]

# 期间正则：2025Q1 / 1Q25 / 25Q1 / 2025 年第一季度 / 2024 年度 等
_PERIOD_PATTERNS = [
    (re.compile(r"(20\d{2})\s*年\s*(?:第)?([一二三四])季度"), "quarter_cn"),
    (re.compile(r"(20\d{2})\s*[Qq]([1-4])"), "quarter_q"),
    (re.compile(r"([1-4])\s*[Qq]\s*(\d{2})"), "quarter_short"),
    (re.compile(r"(\d{2})\s*[Qq]([1-4])"), "quarter_short2"),
    (re.compile(r"(20\d{2})\s*年(?:度|全年)?"), "annual"),
    # 裸季度（无年份，如"一季度"）：语料为单标的固定期，年份取语料截止年
    (re.compile(r"(?:第)?([一二三四])季度"), "quarter_bare"),
]
_CN_QUARTER = {"一": 1, "二": 2, "三": 3, "四": 4}
_CORPUS_YEAR = CORPUS_CUTOFF[:4]  # 裸季度默认年份（语料覆盖 2024A–2025Q1）

def normalize_period(text: str):
    """期间归一：各种写法 → "2025Q1" / "2024A" 等规范标签；识别不出返回 None。"""
    for pat, kind in _PERIOD_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        if kind == "quarter_cn":
            return f"{m.group(1)}Q{_CN_QUARTER[m.group(2)]}"
        if kind == "quarter_q":
            return f"{m.group(1)}Q{m.group(2)}"
        if kind in ("quarter_short", "quarter_short2"):
            # quarter_short: 1Q25 → 组1=季度、组2=年份；quarter_short2: 25Q1 → 组1=年份、组2=季度
            if kind == "quarter_short":
                return f"20{m.group(2)}Q{m.group(1)}"
            return f"20{m.group(1)}Q{m.group(2)}"
        if kind == "annual":
            return f"{m.group(1)}A"
        if kind == "quarter_bare":
            q = m.group(1) or m.group(2)
            return f"{_CORPUS_YEAR}Q{_CN_QUARTER[q]}"
    return None


# 指引区间：19%到21% / 19%-21% / 19%至21% / 19%~21%
_RANGE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*[%％]?\s*(?:到|至|~|～|-|–|—)\s*(\d+(?:\.\d+)?)\s*[%％]")
# 单值：毛利率为22.5% / 毛利率22.5% / 净利578百万美元
_VALUE_RE = re.compile(r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*(%|％|百万美元|百万人民币|亿(?:美元|人民币|元)?|万美元|万元|美元|人民币|元)?")


def _parse_value(num_str: str) -> float:
    return float(num_str.replace(",", ""))


def extract_facts_from_text(text: str, doc_id: str, page_no: int,
                            standard: str, currency: str,
                            doc_type: str = "research_note") -> list:
    """正文句子 → facts 行列表。

    规则：
    - 句内同时出现指标与数值 → 抽一条 fact（period 取句内或全文归一期）；
    - 指引区间（"指引…19%到21%"）拆为上下限两条 fact；
    - quote 保留数值前后片段，供闸门回查。
    """
    facts = []
    default_period = normalize_period(text) or ""
    for sent in re.split(r"(?<=[。！？；;\n])", text):
        if not sent.strip():
            continue
        period = normalize_period(sent) or default_period
        for pat, metric in _METRIC_PATTERNS:
            for m in pat.finditer(sent):
                seg = sent[max(0, m.start() - 2):]  # 指标词及其后文，用于取数
                is_guidance = "指引" in sent
                if is_guidance:
                    rng = _RANGE_RE.search(seg)
                    if rng:
                        lo, hi = float(rng.group(1)), float(rng.group(2))
                        q = sent.strip()
                        for name, v in ((f"{metric}指引下限", lo), (f"{metric}指引上限", hi)):
                            facts.append(_fact(doc_id, page_no, name, period, standard,
                                               currency, v, "%", q, doc_type))
                        break
                val = _VALUE_RE.search(seg[len(m.group(0)):] if len(seg) > len(m.group(0)) else seg)
                if val:
                    v = _parse_value(val.group(1))
                    unit = (val.group(2) or "").strip() or ""
                    unit = {"％": "%"}.get(unit, unit)
                    facts.append(_fact(doc_id, page_no, metric, period, standard,
                                       currency, v, unit or "%", sent.strip(), doc_type))
                break  # 同一句同一指标只抽一次
    return facts


def _fact(doc_id, page_no, metric, period, standard, currency, value, unit,
          quote, doc_type):
    return {"doc_id": doc_id, "page_no": page_no, "metric": metric, "period": period,
            "entity": "中芯国际", "standard": standard, "currency": currency,
            "value": value, "unit": unit, "quote": quote,
            "confidence": 1.0, "doc_type": doc_type}


# 表格指标名归一：表内"主营收入"等 → 规范指标
_TABLE_METRIC_MAP = [
    (re.compile(r"(?:主营|营业)?(?:收入|营收)"), "营收"),
    (re.compile(r"归母净利|归属.*净利|净利"), "归母净利"),
    (re.compile(r"毛利"), "毛利"),
    (re.compile(r"资本(?:开|支)出?"), "资本开支"),
    (re.compile(r"产能利用率"), "产能利用率"),
]


def _to_numeric(raw) -> float | None:
    """表格单元格 → 数值：剥离 %、逗号、空格；非数值（如"N/A""—"）返回 None。"""
    if raw in (None, ""):
        return None
    s = str(raw).replace(",", "").replace("，", "").strip()
    if s.endswith("%") or s.endswith("％"):
        s = s[:-1].strip()
    try:
        return float(s)
    except ValueError:
        return None


def fact_from_table_row(row: dict, doc_id: str, standard: str, currency: str,
                        doc_type: str = "research_note") -> dict:
    """表格单元格行（继承表级单位）→ fact。value 去千分位/百分号转 numeric。"""
    metric_cell = str(row.get("metric_cell", "")).strip()
    metric = metric_cell
    for pat, name in _TABLE_METRIC_MAP:
        if pat.search(metric_cell):
            metric = name
            break
    raw_value = row.get("value")
    value = _to_numeric(raw_value)
    return {"doc_id": doc_id, "page_no": row.get("page_no", 1), "metric": metric,
            "period": row.get("period", ""), "entity": "中芯国际",
            "standard": standard, "currency": currency, "value": value,
            "unit": row.get("unit") or "", "quote": f"{metric_cell} {raw_value}",
            "confidence": row.get("confidence", 1.0), "doc_type": doc_type}


def usable_for_derivation(fact: dict) -> bool:
    """confidence < 0.6 的 fact 不参与派生计算（守 R6）。"""
    return float(fact.get("confidence", 1.0)) >= 0.6
