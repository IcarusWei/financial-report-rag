"""离线建库入口（TDD 文档模块表：ingest.build，跑一次，幂等）。

流程：parse PDF → 元数据 → 清噪切块 → 表格抽取 → 槽位化 facts
→ BGE-M3 向量化 → 全部写入 PostgreSQL（按 doc_id 先删再插）。

用法：python -m rag.ingest.build [--data 目录]
"""
import argparse
import sys

from rag.db import (connect, init_schema, clear_doc, insert_document,
                    insert_pages, insert_chunks, insert_facts)
from rag.ingest.parse import parse_pdf
from rag.ingest.chunk import Chunker
from rag.ingest.table import extract_table_rows
from rag.ingest.facts import extract_facts_from_text, fact_from_table_row
from rag.config import DATA_DIR


def build_document(conn, pdf_path: str, embedder, parsed: dict = None) -> dict:
    """单个 PDF → 入库。返回统计信息。parsed 可传入已解析结果避免重复解析。"""
    parsed = parsed or parse_pdf(pdf_path)
    doc = parsed["document"]
    doc_id = doc["doc_id"]

    # 幂等：按 doc_id 先删再插（TDD 6 异常表）
    clear_doc(conn, doc_id)
    insert_document(conn, doc)
    insert_pages(conn, parsed["pages"])

    # 文本通道：清噪 + 切块 + 向量化
    chunker = Chunker()
    chunks = chunker.chunk_pages(parsed["pages"])
    if chunks and embedder is not None:
        embs = embedder.embed_texts([c["text"] for c in chunks])
        for c, e in zip(chunks, embs):
            c["embedding"] = e

    # 表格通道：对齐抽单元格 → 继承进 facts
    facts = []
    for t in parsed["tables"]:
        rows = extract_table_rows(t["rows"], cell_x=t.get("cell_x"))
        for r in rows:
            r["page_no"] = t["page_no"]
            facts.append(fact_from_table_row(r, doc_id, doc["standard"], doc["currency"],
                                             doc["doc_type"]))

    # 正文槽位化 facts
    for p in parsed["pages"]:
        facts.extend(extract_facts_from_text(p["text"], doc_id, p["page_no"],
                                             doc["standard"], doc["currency"],
                                             doc["doc_type"]))

    insert_chunks(conn, chunks)
    insert_facts(conn, facts)
    return {"doc_id": doc_id, "chunks": len(chunks), "facts": len(facts),
            "pages": len(parsed["pages"])}


def main():
    ap = argparse.ArgumentParser(description="财报 RAG 离线建库")
    ap.add_argument("--data", default=str(DATA_DIR), help="PDF 语料目录")
    ap.add_argument("--no-embed", action="store_true",
                    help="跳过向量化（BM25 召回先行；向量可后用 scripts/backfill_embeddings.py 回填）")
    args = ap.parse_args()

    import glob
    pdfs = sorted(glob.glob(f"{args.data}/*.pdf"))
    if not pdfs:
        print(f"目录 {args.data} 下没有 PDF", file=sys.stderr)
        return

    # embedding 懒加载：模型不可用或 --no-embed 时仍可建库（向量路降级/后补）
    from rag.ingest.embed import Embedder
    embedder = None if args.no_embed else Embedder()

    # curated facts（人工核验引用，自动定位页码）
    from rag.ingest.seed_facts import CURATED_DOCS, build_curated_facts
    parsed_by_key = {}
    key_by_docid = {m["doc_id"]: k for k, m in CURATED_DOCS.items()}

    with connect() as conn:
        init_schema(conn)
        for pdf in pdfs:
            parsed = parse_pdf(pdf)
            stat = build_document(conn, pdf, embedder, parsed=parsed)
            key = key_by_docid.get(parsed["document"]["doc_id"])
            if key:
                parsed_by_key[key] = parsed
            print(f"[OK] {stat['doc_id']}: pages={stat['pages']} "
                  f"chunks={stat['chunks']} facts={stat['facts']}")

        curated = build_curated_facts(parsed_by_key)
        insert_facts(conn, curated)
        print(f"[OK] curated facts: {len(curated)}")


if __name__ == "__main__":
    main()
