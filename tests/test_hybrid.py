"""混合召回与重排单测（技术 Spec 5 步骤②–④、TDD 3 步骤3–5）。

验收断言：
1. RRF 融合：向量 top-30 + 关键词 top-30 → 30 块，两路均命中的块排名靠前；
2. 单路为空时用另一路（降级）；
3. 两路都空 → 返回空，编排层回答"语料中未找到"；
4. 重排：取 top-8 且同文档 ≤2 块；
5. 重排超时 → 降级 RRF 原序取 8；
6. group_by_doc：每文档只留最佳块（一文档一证据位）。
"""
from rag.retrieve.hybrid import rrf_fuse, hybrid_recall
from rag.retrieve.rerank import rerank, group_by_doc


def _chunk(cid, doc="d1", text="毛利率为22.5%"):
    return {"chunk_id": cid, "doc_id": doc, "page_no": 1, "kind": "text", "text": text}


class TestRRF:
    def test_both_routes_ranked_first(self):
        """两路都命中的块 RRF 分最高。"""
        vec = [_chunk(1), _chunk(2), _chunk(3)]
        kw = [_chunk(2), _chunk(4), _chunk(1)]
        fused = rrf_fuse(vec, kw, k=60)
        assert fused[0]["chunk_id"] == 2          # 两路第1名，RRF 最大
        ids = [c["chunk_id"] for c in fused]
        assert set(ids) == {1, 2, 3, 4}

    def test_rrf_formula(self):
        """RRF score = Σ 1/(k+rank)，k=60。"""
        vec = [_chunk(1)]
        kw = [_chunk(1)]
        fused = rrf_fuse(vec, kw, k=60)
        assert abs(fused[0]["_score"] - (1 / 61 + 1 / 61)) < 1e-9

    def test_single_route_fallback(self):
        """一路为空 → 用另一路（TDD 6 降级表）。"""
        fused = rrf_fuse([], [_chunk(5), _chunk(6)])
        assert [c["chunk_id"] for c in fused] == [5, 6]


class TestHybridRecall:
    def test_both_empty_returns_empty(self):
        """两路都空 → 空（上层回答"语料中未找到"，不生成）。"""
        assert hybrid_recall("完全无关问题", vector_store=[], bm25_store=[]) == []

    def test_recall_returns_fused_chunks(self):
        chunks = [_chunk(i, text=f"文本{i} 毛利率") for i in range(10)]
        out = hybrid_recall("毛利率", vector_store=chunks, bm25_store=chunks, top_k=30)
        assert len(out) == 10
        assert all("_score" in c for c in out)


class TestRerank:
    def test_top8_same_doc_max2(self):
        """重排取 top-8，且同一文档最多 2 块。"""
        chunks = [_chunk(i, doc=f"d{i % 5}") for i in range(20)]  # 5 个文档轮流
        out = rerank("毛利率", chunks, model=None, top_k=8)
        assert len(out) == 8
        from collections import Counter
        per_doc = Counter(c["doc_id"] for c in out)
        assert all(v <= 2 for v in per_doc.values())

    def test_timeout_degrades_to_rrf_order(self):
        """重排器抛超时 → 降级为 RRF 原序取 8，不抛错。"""

        class Boom:
            def rerank(self, *a, **k):
                raise TimeoutError("rerank timeout")

        chunks = [_chunk(i, doc=f"d{i % 5}") for i in range(20)]
        out = rerank("毛利率", chunks, model=Boom(), top_k=8)
        assert len(out) == 8


class TestGroupByDoc:
    def test_one_evidence_slot_per_doc(self):
        """按文档分组：每文档只保留最佳（分最高）块。"""
        chunks = [
            {**_chunk(1, doc="a"), "_score": 0.9},
            {**_chunk(2, doc="a"), "_score": 0.5},
            {**_chunk(3, doc="b"), "_score": 0.7},
        ]
        grouped = group_by_doc(chunks)
        assert {g["doc_id"] for g in grouped} == {"a", "b"}
        a = next(g for g in grouped if g["doc_id"] == "a")
        assert a["chunk_id"] == 1                # 留最佳块
