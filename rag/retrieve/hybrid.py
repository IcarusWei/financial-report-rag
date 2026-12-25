"""混合召回：向量精确余弦 + 关键词 BM25，RRF 融合（技术 Spec 5 步骤②）。

向量检索采用全表精确计算（语料约 500 块，spec 明确允许）；
关键词检索用 jieba 分词 + BM25，防"归母净利润"被当"净利润"（财务术语精确匹配）。
"""
import math

import jieba

RRF_K = 60  # RRF 常数（技术 Spec：RRF 融合）


def tokenize(text: str) -> list:
    """中文分词（jieba），BM25 与关键词匹配共用。"""
    return [t for t in jieba.lcut(text) if t.strip()]


def rrf_fuse(vector_ranked: list, keyword_ranked: list, k: int = RRF_K) -> list:
    """Reciprocal Rank Fusion：score = Σ 1/(k + rank)。

    输入两路已排序的 chunk 列表；输出按融合分降序、去重后的 chunk 列表
    （附加 "_score" 字段）。单路为空时用另一路（降级）。
    """
    scores, order = {}, {}
    for rank, c in enumerate(vector_ranked):
        cid = c["chunk_id"]
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank + 1)
        order.setdefault(cid, c)
    for rank, c in enumerate(keyword_ranked):
        cid = c["chunk_id"]
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank + 1)
        order.setdefault(cid, c)
    out = []
    for cid, s in sorted(scores.items(), key=lambda x: -x[1]):
        item = dict(order[cid])
        item["_score"] = s
        out.append(item)
    return out


class BM25Index:
    """轻量 BM25（Okapi）实现，基于 jieba 分词。"""

    def __init__(self, chunks: list):
        self.chunks = chunks
        self.docs_tokens = [tokenize(c.get("text", "")) for c in chunks]
        self.doc_lens = [len(t) for t in self.docs_tokens]
        self.avg_len = sum(self.doc_lens) / max(len(self.doc_lens), 1)
        self.df = {}
        for toks in self.docs_tokens:
            for t in set(toks):
                self.df[t] = self.df.get(t, 0) + 1
        self.n = len(chunks)
        self.k1, self.b = 1.5, 0.75

    def search(self, question: str, top_k: int = 30) -> list:
        """返回按 BM25 分降序的 chunk 列表（score 附在 _bm25）。"""
        q_tokens = tokenize(question)
        results = []
        for i, doc_toks in enumerate(self.docs_tokens):
            score = 0.0
            tf = {}
            for t in doc_toks:
                tf[t] = tf.get(t, 0) + 1
            for t in q_tokens:
                if t not in tf:
                    continue
                idf = math.log((self.n - self.df.get(t, 0) + 0.5) / (self.df.get(t, 0) + 0.5) + 1)
                denom = tf[t] + self.k1 * (1 - self.b + self.b * self.doc_lens[i] / self.avg_len)
                score += idf * tf[t] * (self.k1 + 1) / denom
            if score > 0:
                item = dict(self.chunks[i])
                item["_bm25"] = score
                results.append(item)
        results.sort(key=lambda x: -x["_bm25"])
        return results[:top_k]


def hybrid_recall(question: str, vector_store: list, bm25_store: list,
                  top_k: int = 30, embedder=None) -> list:
    """混合召回主入口。

    - vector_store: 已含 embedding 的 chunk 列表（余弦精确检索）；
    - bm25_store:   BM25 索引的 chunk 列表；
    - embedder:     提供 embed_query() 的模型封装；为 None 时向量路按原序。
    两路均空 → 返回 []（上层回答"语料中未找到"，不生成）。
    """
    if not vector_store and not bm25_store:
        return []

    # 向量路：余弦相似度精确计算
    vec_ranked = []
    if vector_store:
        if embedder is not None:
            q_emb = embedder.embed_query(question)
            scored = []
            for c in vector_store:
                sim = _cosine(q_emb, c.get("embedding"))
                if sim is not None:
                    item = dict(c)
                    item["_vec_sim"] = sim
                    scored.append(item)
            scored.sort(key=lambda x: -x["_vec_sim"])
            vec_ranked = scored[:top_k]
        else:
            vec_ranked = list(vector_store)[:top_k]

    # 关键词路：BM25
    kw_ranked = []
    if bm25_store:
        kw_ranked = BM25Index(bm25_store).search(question, top_k=top_k)

    return rrf_fuse(vec_ranked, kw_ranked)[:top_k]


def _cosine(a, b):
    """余弦相似度；任一向量缺失返回 None。"""
    if a is None or b is None:
        return None
    import numpy as np
    va, vb = np.asarray(a, dtype="float32"), np.asarray(b, dtype="float32")
    na, nb = float(np.linalg.norm(va)), float(np.linalg.norm(vb))
    if na == 0 or nb == 0:
        return None
    return float(np.dot(va, vb) / (na * nb))
