"""answer.render：证据格式化与时效标签（R3）。"""
from datetime import date, datetime


def _to_date(d) -> date:
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    return date.fromisoformat(str(d)[:10])


def staleness_label(publish_date, ref_date) -> str:
    """时效标签（R3）：非最新文档始终显示报告日期；超过 90 天提示"表述可能已过时"。"""
    if not publish_date:
        return ""
    pub, ref = _to_date(publish_date), _to_date(ref_date)
    label = f"报告日期 {pub.isoformat()}"
    if (ref - pub).days > 90:
        label += "（表述可能已过时）"
    return label


def format_evidence(evidence: list, doc_dates: dict = None,
                    ref_date=None) -> list:
    """给证据块附上文档发布日期与时效标签（前端展示"印刷页 p.X（PDF 第 Y 页）"）。"""
    doc_dates = doc_dates or {}
    out = []
    for e in evidence:
        item = dict(e)
        pub = doc_dates.get(e.get("doc_id"))
        item["publish_date"] = str(pub) if pub else None
        item["staleness"] = staleness_label(pub, ref_date or date.today())
        out.append(item)
    return out
