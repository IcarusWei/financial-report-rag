# -*- coding: utf-8 -*-
"""烟测脚本：解析全部 PDF，打印元数据与表格数（调试用，不入正式流程）。"""
import glob
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
logging.disable(logging.WARNING)
from rag.ingest.parse import parse_pdf  # noqa: E402

for pdf in sorted(glob.glob("source_datas/*.pdf")):
    try:
        r = parse_pdf(pdf)
        d = r["document"]
        print("{:26s} type={:13s} date={} std={:4s} ccy={} period={} pages={} tables={}".format(
            d["doc_id"][:26], d["doc_type"], d["publish_date"], d["standard"],
            d["currency"], d["period_covered"], d["page_count"], len(r["tables"])))
    except Exception as e:
        print("FAIL", pdf[:30], repr(e)[:100])
