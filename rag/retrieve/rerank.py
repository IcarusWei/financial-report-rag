"""重排与按文档分组（技术 Spec 5 步骤③–④）。

- rerank: bge-reranker 精排取 top-8，同文档最多 2 块；超时/失败降级为 RRF 原序。
- group_by_doc: 每份文档只保留最佳块，形成"一文档一证据位"（跨机构对比一行一机构的基础）。
"""
from collections import Counter

PER_DOC_LIMIT = 2   # 同文档最多 2 块（控制上下文长度，直接决定成本）


def _dedupe_per_doc(chunks, top_k):
    """按序取块，同文档最多 PER_DOC_LIMIT 块。"""
    counts = Counter()
    out = []
    for c in chunks:
        doc = c.get("doc_id")
        if counts[doc] >= PER_DOC_LIMIT:
            continue
        counts[doc] += 1
        out.append(c)
        if len(out) >= top_k:
            break
    return out


def rerank(question: str, chunks: list, model=None, top_k: int = 8) -> list:
    """精排取 top-8。

    model: 提供 rerank(question, texts) -> [score] 的重排器；None 或抛错/超时
    时降级为 RRF 原序（_score 降序）取 8。
    """
    if not chunks:
        return []
    if model is not None:
        try:
            texts = [c.get("text", "") for c in chunks]
            scores = model.rerank(question, texts)
            ranked = [dict(c, _rerank_score=s) for c, s in zip(chunks, scores)]
            ranked.sort(key=lambda x: -x["_rerank_score"])
            return _dedupe_per_doc(ranked, top_k)
        except Exception:       # 超时/显存不足等 → 降级，不阻断（TDD 6 降级表）
            pass
    ranked = sorted(chunks, key=lambda c: -c.get("_score", 0.0))
    return _dedupe_per_doc(ranked, top_k)


def group_by_doc(chunks: list) -> list:
    """每份文档只保留最佳（_score 最高）块。"""
    best = {}
    for c in chunks:
        doc = c.get("doc_id")
        if doc not in best or c.get("_score", 0.0) > best[doc].get("_score", 0.0):
            best[doc] = c
    return [best[d] for d in best]
