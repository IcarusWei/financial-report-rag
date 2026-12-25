# -*- coding: utf-8 -*-
"""向量回填：对 chunks 表中 embedding 为空的行用 BGE-M3 逐步编码并写回。

设计动机：本机 CPU 上 BGE-M3 编码极慢（约 30–60 秒/块），全量建库需数小时。
因此建库阶段允许无向量（BM25 召回先行），本脚本在后台慢慢回填向量，
不阻塞问答验收。幂等：只处理 embedding IS NULL 的行，可反复运行。

用法：python -m scripts.backfill_embeddings [--batch 8] [--limit 0]
"""
import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
os.environ.setdefault("OMP_NUM_THREADS", "8")

import numpy as np  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0, help="只回填 N 块（调试）")
    args = ap.parse_args()

    from rag.db import connect
    from rag.ingest.embed import Embedder

    embedder = Embedder()
    if embedder.embed_query("测试") is None:
        print("embedding 模型不可用，退出")
        return

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT chunk_id, text FROM chunks WHERE embedding IS NULL ORDER BY chunk_id")
        rows = cur.fetchall()
    if args.limit:
        rows = rows[:args.limit]
    print(f"待回填 {len(rows)} 块", flush=True)

    t0 = time.time()
    done = 0
    for i in range(0, len(rows), args.batch):
        batch = rows[i:i + args.batch]
        vecs = embedder.embed_texts([r[1] for r in batch])
        with connect() as conn, conn.cursor() as cur:
            for (cid, _), v in zip(batch, vecs):
                if v is None:
                    continue
                cur.execute("UPDATE chunks SET embedding = %s WHERE chunk_id = %s",
                            (np.asarray(v, dtype="float32").tobytes(), cid))
            conn.commit()
        done += len(batch)
        rate = done / max(time.time() - t0, 1) * 60
        print(f"  {done}/{len(rows)}  速率 {rate:.1f} 块/分  已用 {time.time()-t0:.0f}s", flush=True)
    print("回填完成", flush=True)


if __name__ == "__main__":
    main()
