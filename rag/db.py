"""PostgreSQL 存储层（便携版 PG，普通用户进程启动）。

按技术 Spec 数据模型建表：documents / pages / chunks / facts。
适配说明：本机无 Docker，向量列存 bytea（float32），检索时载入内存做
精确余弦——spec 本身允许（"500 条向量不建 HNSW，全表精确检索已够"）。
embedding 维度与 BGE-M3 一致（1024）。
"""
import os

import numpy as np
import psycopg

from rag.config import DB_DSN

EMBED_DIM = 1024   # BGE-M3 dense 维度

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS documents (
  doc_id text PRIMARY KEY, org text,
  doc_type text NOT NULL,            -- annual_report | research_note | minutes
  publish_date date, period_covered text NOT NULL,   -- 2024A | 2025Q1
  standard text NOT NULL, currency text NOT NULL,    -- IFRS|CAS / USD|CNY
  page_count int NOT NULL, file_path text NOT NULL);

CREATE TABLE IF NOT EXISTS pages (
  doc_id text REFERENCES documents ON DELETE CASCADE, page_no int NOT NULL,  -- PDF 物理页
  printed_page_no int,                               -- 纸面印刷页码
  text text NOT NULL, has_table bool NOT NULL DEFAULT false,
  PRIMARY KEY (doc_id, page_no));

CREATE TABLE IF NOT EXISTS chunks (
  chunk_id bigserial PRIMARY KEY, doc_id text NOT NULL, page_no int NOT NULL,
  kind text NOT NULL,                -- text | table
  text text NOT NULL, tsv tsvector, embedding bytea);

CREATE TABLE IF NOT EXISTS facts (
  fact_id bigserial PRIMARY KEY, doc_id text NOT NULL, page_no int NOT NULL,
  metric text NOT NULL, period text NOT NULL, entity text NOT NULL DEFAULT '中芯国际',
  standard text NOT NULL, currency text NOT NULL, value numeric,
  unit text NOT NULL, quote text NOT NULL, confidence numeric NOT NULL DEFAULT 1.0,
  doc_type text NOT NULL DEFAULT 'research_note');

CREATE INDEX IF NOT EXISTS chunks_doc_idx ON chunks (doc_id, page_no);
"""


def connect(dsn: str = None) -> psycopg.Connection:
    return psycopg.connect(dsn or DB_DSN)


def init_schema(conn: psycopg.Connection) -> None:
    """建表（幂等）。"""
    with conn.cursor() as cur:
        cur.execute(SCHEMA_SQL)
    conn.commit()


def clear_doc(conn: psycopg.Connection, doc_id: str) -> None:
    """按 doc_id 先删（documents 级联 pages；chunks/facts 手动删），保证 build 可重跑。"""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM chunks WHERE doc_id = %s", (doc_id,))
        cur.execute("DELETE FROM facts WHERE doc_id = %s", (doc_id,))
        cur.execute("DELETE FROM documents WHERE doc_id = %s", (doc_id,))
    conn.commit()


def insert_document(conn, d: dict) -> None:
    from datetime import date
    pub = d.get("publish_date")
    if isinstance(pub, str) and pub:
        pub = date.fromisoformat(pub)
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO documents (doc_id, org, doc_type, publish_date, period_covered,
               standard, currency, page_count, file_path)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (doc_id) DO NOTHING""",
            (d["doc_id"], d.get("org"), d["doc_type"], pub, d["period_covered"],
             d["standard"], d["currency"], d["page_count"], d["file_path"]))
    conn.commit()


def insert_pages(conn, pages: list) -> None:
    with conn.cursor() as cur:
        for p in pages:
            cur.execute(
                """INSERT INTO pages (doc_id, page_no, printed_page_no, text, has_table)
                   VALUES (%s,%s,%s,%s,%s) ON CONFLICT (doc_id, page_no) DO NOTHING""",
                (p["doc_id"], p["page_no"], p.get("printed_page_no"), p["text"],
                 bool(p.get("has_table"))))
    conn.commit()


def insert_chunks(conn, chunks: list) -> None:
    """chunks：embedding 以 float32 bytea 存储；tsv 用 jieba 分词后 'simple' 配置。"""
    from rag.retrieve.hybrid import tokenize
    with conn.cursor() as cur:
        for c in chunks:
            emb = c.get("embedding")
            emb_bytes = np.asarray(emb, dtype="float32").tobytes() if emb is not None else None
            tokens = " ".join(tokenize(c["text"]))
            cur.execute(
                """INSERT INTO chunks (doc_id, page_no, kind, text, tsv, embedding)
                   VALUES (%s,%s,%s,%s,to_tsvector('simple', %s), %s)""",
                (c["doc_id"], c["page_no"], c.get("kind", "text"), c["text"],
                 tokens, emb_bytes))
    conn.commit()


def insert_facts(conn, facts: list) -> None:
    with conn.cursor() as cur:
        for f in facts:
            cur.execute(
                """INSERT INTO facts (doc_id, page_no, metric, period, entity, standard,
                   currency, value, unit, quote, confidence, doc_type)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (f["doc_id"], f["page_no"], f["metric"], f["period"],
                 f.get("entity", "中芯国际"), f["standard"], f["currency"],
                 f.get("value"), f.get("unit", ""), f.get("quote", ""),
                 f.get("confidence", 1.0), f.get("doc_type", "research_note")))
    conn.commit()


def load_all(dsn: str = None) -> tuple:
    """全量载入内存：返回 (facts, pages_dict, chunk_store)。

    pages_dict: {(doc_id, page_no): text} —— 闸门引用回查底册
    chunk_store: [{chunk_id, doc_id, page_no, kind, text, embedding(ndarray)}]
    """
    with connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT doc_id, page_no, metric, period, entity, standard,
                           currency, value, unit, quote, confidence, doc_type FROM facts""")
            facts = []
            for row in cur.fetchall():
                facts.append({"doc_id": row[0], "page_no": row[1], "metric": row[2],
                              "period": row[3], "entity": row[4], "standard": row[5],
                              "currency": row[6], "value": float(row[7]) if row[7] is not None else None,
                              "unit": row[8], "quote": row[9], "confidence": float(row[10]),
                              "doc_type": row[11]})
            cur.execute("SELECT doc_id, page_no, text FROM pages")
            pages = {(r[0], r[1]): r[2] for r in cur.fetchall()}
            cur.execute("SELECT chunk_id, doc_id, page_no, kind, text, embedding FROM chunks")
            chunk_store = []
            for r in cur.fetchall():
                emb = np.frombuffer(r[5], dtype="float32") if r[5] else None
                chunk_store.append({"chunk_id": r[0], "doc_id": r[1], "page_no": r[2],
                                    "kind": r[3], "text": r[4], "embedding": emb})
    return facts, pages, chunk_store


def render_page_png(doc_id: str, page_no: int) -> bytes | None:
    """渲染引用页 PNG（GET /api/cite）：从 documents.file_path 打开 PDF 渲染。"""
    try:
        import fitz
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT file_path FROM documents WHERE doc_id = %s", (doc_id,))
            row = cur.fetchone()
        if not row or not os.path.exists(row[0]):
            return None
        pdf = fitz.open(row[0])
        if not (1 <= page_no <= pdf.page_count):
            return None
        pix = pdf[page_no - 1].get_pixmap(dpi=110)
        return pix.tobytes("png")
    except Exception:
        return None
