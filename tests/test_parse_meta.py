"""元数据识别单测（技术 Spec 4.1：机构名、报告日期、文档类型、准则、币种）。

元数据决定 R2/R3/R4 能否生效，从首页正则提取。
"""
from rag.ingest.parse import parse_metadata


def test_research_note_metadata():
    """研报首页：机构、日期、类型、准则、币种。"""
    first_page = (
        "光大证券\n证券研究报告\n中芯国际（688981.SH/00981.HK）2025 年一季度业绩点评\n"
        "2025 年 5 月 11 日\n买入（维持）\n当前价：63.20 元\n"
        "本报告按照国际财务报告准则编制，货币单位为美元。\n"
    )
    meta = parse_metadata(first_page, page_count=5, file_path="gd.pdf")
    assert meta["org"] == "光大证券"
    assert meta["doc_type"] == "research_note"
    assert meta["publish_date"] == "2025-05-11"
    assert meta["standard"] == "IFRS"
    assert meta["currency"] == "USD"


def test_annual_report_metadata():
    """222 页年报单独标 annual_report，A 股准则 + 人民币。"""
    first_page = "中芯国际集成电路制造有限公司\n2024 年年度报告\n（A 股）\n报告期：2024 年 1 月 1 日至 2024 年 12 月 31 日"
    meta = parse_metadata(first_page, page_count=222, file_path="annual.pdf")
    assert meta["doc_type"] == "annual_report"
    assert meta["period_covered"] == "2024A"


def test_minutes_metadata():
    """调研纪要识别 + 发布日期。"""
    first_page = "中芯国际机构调研纪要\n调研时间：2025 年 5 月 9 日\n参与机构：多家券商"
    meta = parse_metadata(first_page, page_count=20, file_path="jyd.pdf")
    assert meta["doc_type"] == "minutes"
    assert meta["publish_date"] == "2025-05-09"


def test_doc_type_by_page_count_fallback():
    """正文无关键词时，按页数兜底：页数 >100 判年报。"""
    meta = parse_metadata("中芯国际 集成电路制造", page_count=222, file_path="x.pdf")
    assert meta["doc_type"] == "annual_report"
