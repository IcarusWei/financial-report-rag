"""编排层：一次问答的 9 步流程（TDD 第 3 节）。

intent → 短路判断 → hybrid_recall → rerank → group_by_doc → conflict_detect
→ generate → gates → 输出。
依赖通过构造函数注入（便于测试桩替换）；真实依赖由工厂函数组装。
"""
from rag.retrieve.intent import parse_intent
from rag.retrieve.rerank import group_by_doc
from rag.answer.conflict import conflict_detect
from rag.answer.gates import run_gates

NOT_FOUND_ANSWER = "语料中未找到相关内容，无法回答。"


class Orchestrator:
    """问答编排器。ask() 返回契约 dict（非生成器），由 API 层转 SSE。"""

    def __init__(self, retriever=None, generator=None, facts=None, pages=None,
                 embeddings=None, doc_dates=None, doc_types=None):
        """
        retriever:  提供 retrieve(question, top_k) -> [chunk] 的对象
        generator:  answer.generate.Generator
        facts:      facts 表行列表（差异检测输入）
        pages:      {(doc_id, page_no): 页文本}（闸门回查底册）
        embeddings: chunk 列表（含 embedding，向量路）——retriever 内部使用
        doc_dates:  {doc_id: publish_date}（R3 时效标签）
        doc_types:  {doc_id: doc_type}
        """
        self.retriever = retriever
        self.generator = generator
        self.facts = facts or []
        self.pages = pages or {}
        self.doc_dates = doc_dates or {}
        self.doc_types = doc_types or {}

    # ── 步骤 1–2：意图解析与短路 ──
    def _resolve(self, question: str) -> dict:
        return parse_intent(question)

    def ask(self, question: str, as_of=None, doc_scope=None) -> dict:
        """主入口：返回 {answer, claims, conflicts, refusal, confidence, verified, evidence}。"""
        intent = self._resolve(question)

        # 短路：投资建议 / 语料外期间 → 拒答模板（R5）
        if intent["intent"] == "refuse":
            return {"answer": "", "claims": [], "conflicts": [],
                    "refusal": intent.get("reason") or "该问题不在回答范围内。",
                    "confidence": 1.0, "verified": "full", "evidence": []}

        # ── 步骤 3–5：检索、重排、按文档分组 ──
        chunks = self.retriever.retrieve(question) if self.retriever else []
        if not chunks:
            return {"answer": NOT_FOUND_ANSWER, "claims": [], "conflicts": [],
                    "refusal": None, "confidence": 0.0, "verified": "full",
                    "evidence": []}
        evidence = group_by_doc(chunks)

        # ── 步骤 6：差异检测（生成前完成）──
        conflicts = []
        matched_facts = []
        if intent.get("metric"):
            m, p = intent["metric"], intent.get("period")
            # 指引类 fact 的 metric 形如"毛利率指引下限"，一并纳入；
            # 期间缺失时（explain 降级）按指标跨期间聚合
            rows = [f for f in self.facts
                    if (p is None or f.get("period") == p)
                    and (f.get("metric") == m or f.get("metric", "").startswith(m + "指引"))]
            # 去重（同指标/期间/值/文档只留一条），按采信优先级排序：
            # 公司公告 > 纪要 > 研报（R7 采信顺序），保证前 N 条是一手与高置信事实
            seen, uniq = set(), []
            for f in sorted(rows, key=lambda x: -{"annual_report": 3.0, "minutes": 2.5,
                                                  "research_note": 1.0}.get(x.get("doc_type"), 1.0)):
                key = (f.get("metric"), f.get("period"), f.get("value"),
                       f.get("standard"), f.get("currency"), f.get("doc_id"))
                if key not in seen:
                    seen.add(key)
                    uniq.append(f)
            matched_facts = uniq
            conflicts = conflict_detect(rows)

        # ── 步骤 7：受约束生成 ──
        # facts 作为一等证据注入（带 doc_id/page_no/quote，可被闸门回查）
        blocks = [{"doc_id": f["doc_id"], "page_no": f["page_no"],
                   "text": (f"[fact] {f['metric']}={f['value']}{f.get('unit') or ''}"
                            f"（{f.get('period')}，{f.get('standard')}/{f.get('currency')}）"
                            f"原文：{f.get('quote', '')}")}
                  for f in matched_facts[:16]]
        blocks += [{"doc_id": c["doc_id"], "page_no": c["page_no"],
                    "text": c.get("text", "")} for c in evidence]
        result = self.generator.generate(intent.get("metric") or question,
                                         blocks, conflicts)
        evidence_view = self._evidence_view(evidence)
        if result.get("fallback"):
            return {**result, "verified": "partial", "evidence": evidence_view}

        # ── 步骤 8：三道闸门 ──
        claims, verified, _ = run_gates(result.get("claims") or [],
                                        self.pages, self.facts)

        return {"answer": result.get("answer", ""), "claims": claims,
                # 规范差异判定（facts 计算所得）优先于生成器自述，保证 R7 类型规范
                "conflicts": conflicts or result.get("conflicts") or [],
                "refusal": result.get("refusal"), "confidence": result.get("confidence"),
                "verified": verified, "evidence": evidence_view}

    def _evidence_view(self, evidence: list) -> list:
        """证据块输出视图：附文档发布日期与时效标签（R3）。"""
        from rag.answer.render import format_evidence
        from datetime import date
        ref = date.today()
        # 语料截止期内问答，用最新文档日期作为"最新"参照
        dates = [d for d in self.doc_dates.values() if d]
        if dates:
            ref = max(str(d) for d in dates)
        return format_evidence(evidence, self.doc_dates, ref)
