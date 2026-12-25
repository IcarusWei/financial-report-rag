"""PDF 解析：读 PDF、识别元数据、存页（技术 Spec 4.1）。

产出：
- documents 行：org / doc_type / publish_date / period_covered / standard / currency
- pages 行：doc_id / page_no（PDF 物理页）/ printed_page_no（印刷页）/ text / has_table

元数据决定 R2（口径）/ R3（时效）/ R4（预测标注）能否生效。
"""
import os
import re

from rag.ingest.facts import normalize_period

# ── 元数据识别正则 ──
_DATE_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_ISO_DATE_RE = re.compile(r"(20\d{2})-(\d{1,2})-(\d{1,2})")   # 纪要"调研日期: 2025-05-09"
_ORG_RE = re.compile(r"^[\u4e00-\u9fffA-Za-z]{2,20}证券$")      # 行即机构名（"光大证券"）
_ANNUAL_RE = re.compile(r"(\d{4})\s*年\s*年度报告")
_IFRS_RE = re.compile(r"国际财务报告准则|IFRS")
_CAS_RE = re.compile(r"企业会计准则|中国会计准则|A\s*股准则|A股")
_USD_RE = re.compile(r"美元|USD")
_CNY_RE = re.compile(r"人民币|CNY")
_MINUTES_RE = re.compile(r"调研纪要|机构调研|纪要")
_RESEARCH_RE = re.compile(r"证券研究报告|研究报告|研报|点评|首次覆盖")


def parse_metadata(first_page_text: str, page_count: int, file_path: str) -> dict:
    """从首页文本识别元数据；正文无关键词时按页数兜底（>100 页判年报）。"""
    text = first_page_text or ""

    # 文档类型
    if "年度报告" in text or page_count > 100:
        doc_type = "annual_report"
    elif _MINUTES_RE.search(text):
        doc_type = "minutes"
    elif _RESEARCH_RE.search(text):
        doc_type = "research_note"
    else:
        doc_type = "annual_report" if page_count > 100 else "research_note"

    # 机构名：首个"XX证券"独立行；纪要则无机构
    org = None
    for line in text.splitlines():
        s = line.strip()
        if _ORG_RE.match(s):
            org = s
            break

    # 发布日期（纪要取调研日期，支持"X年X月X日"与 ISO 两种格式）
    m = _DATE_RE.search(text) or _ISO_DATE_RE.search(text)
    publish_date = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None

    # 会计准则与币种（R2 的分组依据）
    if _IFRS_RE.search(text):
        standard = "IFRS"
    elif _CAS_RE.search(text):
        standard = "CAS"
    else:
        standard = "CAS" if doc_type == "annual_report" else "IFRS"
    if _CNY_RE.search(text) and doc_type == "annual_report":
        currency = "CNY"
    elif _USD_RE.search(text):
        currency = "USD"
    elif _CNY_RE.search(text):
        currency = "CNY"
    else:
        currency = "CNY" if doc_type == "annual_report" else "USD"

    # 覆盖期间：年报取标题年份；其他从正文归一，缺省最近季度
    m = _ANNUAL_RE.search(text)
    if doc_type == "annual_report" and m:
        period_covered = f"{m.group(1)}A"
    else:
        period_covered = normalize_period(text) or "2025Q1"

    return {"org": org, "doc_type": doc_type, "publish_date": publish_date,
            "period_covered": period_covered, "standard": standard,
            "currency": currency, "page_count": page_count,
            "file_path": file_path}


def parse_pdf(pdf_path: str) -> dict:
    """PDF → {document, pages, tables}。

    pages: [{doc_id, page_no, printed_page_no, text, has_table}]
    tables: [{page_no, rows, cell_x}]  —— find_tables 抽取的原始表与单元格 x 中心
    """
    import fitz  # PyMuPDF

    doc_id = os.path.splitext(os.path.basename(pdf_path))[0]
    pdf = fitz.open(pdf_path)
    pages, tables = [], []
    for i, page in enumerate(pdf, start=1):
        text = page.get_text("text") or ""
        # 印刷页码：从页脚数字行提取（失败回退 None，引用只显示 PDF 页）
        printed = _extract_printed_page_no(text)
        has_table = page.find_tables().tables is not None and len(page.find_tables().tables) > 0
        pages.append({"doc_id": doc_id, "page_no": i, "printed_page_no": printed,
                      "text": text, "has_table": has_table})
        if has_table:
            for t in page.find_tables().tables:
                rows = [[c for c in row] for row in t.extract()]
                cell_x = _table_cell_x(t)
                tables.append({"page_no": i, "rows": rows, "cell_x": cell_x})
    meta = parse_metadata(pages[0]["text"] if pages else "", pdf.page_count, pdf_path)
    if meta["publish_date"] is None:
        # 首页无日期 → 前 3 页兜底扫描（年报披露日期常在第 2–3 页）
        for p in pages[1:3]:
            m = _DATE_RE.search(p["text"]) or _ISO_DATE_RE.search(p["text"])
            if m:
                meta["publish_date"] = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
                break
    meta["file_path"] = pdf_path
    meta["doc_id"] = doc_id
    pdf.close()
    return {"document": meta, "pages": pages, "tables": tables}


def _extract_printed_page_no(text: str):
    """从页脚独立数字行提取印刷页码；失败返回 None（TDD 8 未决的回退路径）。"""
    for line in reversed((text or "").strip().splitlines()):
        s = line.strip()
        if re.fullmatch(r"\d{1,3}", s):
            return int(s)
    return None


def _table_cell_x(table) -> dict:
    """提取每个单元格的 x 中心坐标 {(row, col): x_center}，供列对齐。"""
    cell_x = {}
    try:
        for r, row in enumerate(table.rows):
            for c, cell in enumerate(row.cells):
                if cell is None:
                    continue
                x0, x1 = cell[0], cell[2]
                cell_x[(r, c)] = (x0 + x1) / 2
    except Exception:
        return None   # 坐标不可得 → 上层走降级路径
    return cell_x
