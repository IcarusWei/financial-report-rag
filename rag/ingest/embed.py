"""本地模型封装：BGE-M3 embedding + bge-reranker 重排（懒加载单例）。

模型较大（BGE-M3 约 2.3GB），首次调用才加载；加载失败返回 None，
调用方走降级路径（向量路原序 / RRF 原序），不阻断问答。
"""
import os
import threading

# CPU 线程数：BGE-M3 在 CPU 上推理，放开多线程（可按机器调整）
os.environ.setdefault("OMP_NUM_THREADS", "8")
os.environ.setdefault("MKL_NUM_THREADS", "8")

import torch  # noqa: E402

from rag.config import EMBED_MODEL, RERANK_MODEL  # noqa: E402

EMBED_MAX_LEN = int(os.getenv("RAG_EMBED_MAX_LEN", "512"))   # 块长 400–600，512 足够
EMBED_BATCH = int(os.getenv("RAG_EMBED_BATCH", "16"))

_lock = threading.Lock()
_embed_model = None
_rerank_model = None


def get_embed_model():
    """懒加载 BGE-M3；不可用返回 None。"""
    global _embed_model
    if _embed_model is not None:
        return _embed_model if _embed_model is not False else None
    with _lock:
        if _embed_model is None:
            try:
                torch.set_num_threads(max(int(os.environ["OMP_NUM_THREADS"]), 4))
                from FlagEmbedding import BGEM3FlagModel
                _embed_model = BGEM3FlagModel(EMBED_MODEL, use_fp16=False)
            except Exception:
                _embed_model = False   # 标记失败，避免重复尝试
    return _embed_model or None


class Embedder:
    """BGE-M3 封装：dense 1024 维向量。"""

    def embed_query(self, text: str) -> list:
        model = get_embed_model()
        if model is None:
            return None
        out = model.encode([text], return_dense=True, return_sparse=False,
                           return_colbert_vecs=False)
        return out["dense_vecs"][0].tolist()

    def embed_texts(self, texts: list) -> list:
        model = get_embed_model()
        if model is None:
            return [None] * len(texts)
        out = model.encode(texts, batch_size=EMBED_BATCH, max_length=EMBED_MAX_LEN,
                           return_dense=True, return_sparse=False,
                           return_colbert_vecs=False)
        return [v.tolist() for v in out["dense_vecs"]]


def get_reranker_adapter():
    """懒加载 bge-reranker 并适配为 rerank(question, texts) -> [score]。"""
    global _rerank_model
    if _rerank_model is not None:
        return _rerank_model if _rerank_model is not False else None
    with _lock:
        if _rerank_model is None:
            try:
                from FlagEmbedding import FlagReranker

                class _Adapter:
                    def __init__(self):
                        self.model = FlagReranker(RERANK_MODEL, use_fp16=False)

                    def rerank(self, question, texts):
                        pairs = [[question, t] for t in texts]
                        return self.model.compute_score(pairs, normalize=True)

                _rerank_model = _Adapter()
            except Exception:
                _rerank_model = False
    return _rerank_model or None
