"""FastAPI 服务（技术 Spec 8 / TDD 第 5 节接口契约）。

POST /api/ask：入参 {question, as_of?, doc_scope?}，SSE 返回三段事件
（evidence → token → done）；refuse 意图短路时仅 done。
GET  /api/cite/{doc_id}/{page}：返回该页 PNG，前端"点引用看原页"。
"""
import json
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse, Response

from rag.orchestrator import Orchestrator


def _sse(name: str, data: dict) -> bytes:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")


def create_app(orchestrator: Orchestrator = None) -> FastAPI:
    """创建 FastAPI 应用。

    orchestrator 可注入桩（测试）；缺省由 build_default() 组装真实依赖。
    app.state.page_png_provider(doc_id, page) -> bytes 由建库后注入（页 PNG 渲染）。
    """
    app = FastAPI(title="财报 RAG", version="0.1.0")
    app.state.orchestrator = orchestrator
    app.state.page_png_provider = None  # 由 runtime 注入（PyMuPDF 渲染）

    @app.post("/api/ask")
    def ask(body: dict):
        question = (body or {}).get("question", "").strip()
        if not question:
            raise HTTPException(status_code=400, detail="question 不能为空")
        orch = app.state.orchestrator
        result = orch.ask(question, as_of=(body or {}).get("as_of"),
                          doc_scope=(body or {}).get("doc_scope"))

        # 编排器返回 dict → 合成 SSE 三段事件；返回生成器 → 直接透传
        if not isinstance(result, dict):
            def gen():
                for item in result:
                    # 生成器可产出 (event, data) 元组或已编码 bytes/str
                    if isinstance(item, tuple):
                        yield _sse(item[0], item[1])
                    elif isinstance(item, bytes):
                        yield item
                    else:
                        yield str(item).encode("utf-8")
            return StreamingResponse(gen(), media_type="text/event-stream")

        def stream():
            yield _sse("evidence", {"chunks": result.get("evidence", []),
                                    "conflicts": result.get("conflicts", [])})
            answer = result.get("answer", "")
            # 简单分段推送（演示级流式；生成器本身已是完整 JSON）
            for i in range(0, len(answer), 24):
                yield _sse("token", {"text": answer[i:i + 24]})
            yield _sse("done", {"claims": {"answer": answer,
                                           "claims": result.get("claims", []),
                                           "conflicts": result.get("conflicts", []),
                                           "refusal": result.get("refusal")},
                                "verified": result.get("verified", "full"),
                                "confidence": result.get("confidence", 0.0)})
        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.get("/api/cite/{doc_id}/{page}")
    def cite(doc_id: str, page: int):
        provider = app.state.page_png_provider
        if provider is None:
            raise HTTPException(status_code=503, detail="页面渲染服务未就绪")
        png = provider(doc_id, page)
        if png is None:
            raise HTTPException(status_code=404, detail="引用页不存在")
        return Response(content=png, media_type="image/png")

    return app


def build_default() -> FastAPI:
    """组装真实依赖（数据库 + 本地模型 + DeepSeek）后的应用。"""
    from rag.db import load_all
    from rag.retrieve.hybrid import hybrid_recall
    from rag.answer.generate import Generator, DeepSeekLLM

    facts, pages, chunk_store = load_all()
    retriever = _PgRetriever(chunk_store, hybrid_recall)
    orch = Orchestrator(retriever=retriever,
                        generator=Generator(llm=DeepSeekLLM()),
                        facts=facts, pages=pages)
    app = create_app(orchestrator=orch)
    from rag.db import render_page_png
    app.state.page_png_provider = render_page_png
    return app


# uvicorn 入口：模块级 app 实例（uvicorn rag.api.main:app --port 8000）。
# 注意：导入时即组装真实依赖（PostgreSQL 需已启动且已建库）；
# 数据库未就绪时的启动报错属预期，先执行 pg_ctl start 再运行本服务。
# 实例化放在 _PgRetriever 类定义之后（见文件末尾）。


class _PgRetriever:
    """检索适配器：hybrid_recall + 重排，供编排器调用。

    RAG_RERANK_ENABLED=0 可关闭重排（CPU 慢机降级路径，走 RRF 原序）；
    重排调用带超时护栏，超时自动降级（对应 TDD 6 降级表）。
    """

    RERANK_TIMEOUT_SEC = 60

    def __init__(self, chunk_store, hybrid_fn):
        self._chunks = chunk_store
        self._hybrid = hybrid_fn
        self._reranker = None

    def retrieve(self, question: str, top_k: int = 8):
        import os
        from rag.retrieve.rerank import rerank
        fused = self._hybrid(question, self._chunks, self._chunks, top_k=30)
        if not fused:
            return []
        model = None
        if os.getenv("RAG_RERANK_ENABLED", "0") == "1":
            model = self._get_reranker()
        if model is None:
            return rerank(question, fused, model=None, top_k=top_k)
        # 带超时护栏执行重排
        from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(rerank, question, fused, model, top_k)
            try:
                return fut.result(timeout=self.RERANK_TIMEOUT_SEC)
            except FutTimeout:
                return rerank(question, fused, model=None, top_k=top_k)  # 降级 RRF 原序

    def _get_reranker(self):
        # 懒加载本地重排模型；不可用时 None（降级 RRF 原序）
        if self._reranker is None:
            try:
                from rag.ingest.embed import get_reranker_adapter
                self._reranker = get_reranker_adapter()
            except Exception:
                self._reranker = False
        return self._reranker or None


# 模块级 uvicorn 入口（PEP 562 惰性导出）：uvicorn 取 rag.api.main:app 属性时
# 才组装真实依赖（PostgreSQL 需已启动且已建库）。直接 import 本模块（如测试）
# 不会触发数据库连接，避免无 PG 环境下测试失败。
def __getattr__(name: str):
    if name == "app":
        return build_default()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
