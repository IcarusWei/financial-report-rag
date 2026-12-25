"""编排管线单测（TDD 第 3 节：一次问答的 9 步流程，全部用桩，不依赖 PG/LLM）。

验收断言：
1. refuse 意图短路：不调用检索与生成；
2. 正常链路：intent → hybrid → rerank → group_by_doc → conflict → generate → gates；
3. 检索全空：返回"语料中未找到"，不调用生成；
4. conflict 结果传入 generate；
5. gates 校验过的 claims 才进入最终答案。
"""
from rag.orchestrator import Orchestrator


class FakeRetriever:
    """检索桩：返回固定分组证据。"""

    def __init__(self, chunks):
        self._chunks = chunks
        self.called = 0

    def retrieve(self, question, top_k=8):
        self.called += 1
        return self._chunks


class FakeGenerator:
    def __init__(self):
        self.last_prompt_conflicts = None
        self.called = 0

    def generate(self, question, evidence_blocks, conflicts):
        self.called += 1
        self.last_prompt_conflicts = conflicts
        return {
            "answer": "2025Q1 毛利率（IFRS）为 22.5%",
            "claims": [{"text": "2025Q1 毛利率（IFRS）为 22.5%",
                        "citations": [{"doc_id": "jyd", "page_no": 7,
                                       "quote": "毛利率为22.5%"}]}],
            "conflicts": conflicts,
            "refusal": None,
            "confidence": 0.9,
        }


def _evidence():
    return [{"chunk_id": 1, "doc_id": "jyd", "page_no": 7, "kind": "text",
             "text": "一季度毛利率为22.5%。", "_score": 1.0}]


def _make_orch(chunks=None, facts=None, pages=None):
    pages = pages or {("jyd", 7): "一季度毛利率为22.5%。"}
    return Orchestrator(retriever=FakeRetriever(chunks if chunks is not None else _evidence()),
                        generator=FakeGenerator(), facts=facts or [], pages=pages)


def test_refusal_short_circuits_pipeline():
    orch = _make_orch()
    out = orch.ask("现在能不能买中芯国际")
    assert out["refusal"] and "投资建议" in out["refusal"]
    assert orch.retriever.called == 0
    assert orch.generator.called == 0


def test_normal_pipeline_orders_and_gates():
    orch = _make_orch()
    out = orch.ask("2025Q1 毛利率")
    assert out["refusal"] is None
    assert len(out["claims"]) == 1                  # 闸门通过的 claim 保留
    assert out["verified"] == "full"


def test_empty_retrieval_no_generation():
    orch = _make_orch(chunks=[])
    out = orch.ask("毫不相干的问题")
    assert "语料中未找到" in out["answer"]
    assert orch.generator.called == 0


def test_conflicts_passed_to_generator():
    facts = [
        {"doc_id": "a", "page_no": 1, "metric": "毛利率指引下限", "period": "2025Q2",
         "entity": "中芯国际", "standard": "IFRS", "currency": "USD", "value": 19.0,
         "unit": "%", "quote": "19%-21%", "confidence": 1.0, "doc_type": "research_note"},
        {"doc_id": "b", "page_no": 1, "metric": "毛利率指引下限", "period": "2025Q2",
         "entity": "中芯国际", "standard": "IFRS", "currency": "USD", "value": 18.0,
         "unit": "%", "quote": "18%-20%", "confidence": 1.0, "doc_type": "research_note"},
    ]
    orch = _make_orch(facts=facts)
    orch.ask("2025Q2 毛利率指引")
    assert orch.generator.last_prompt_conflicts, "冲突必须传入生成器"


def test_conflict_surfaced_in_output():
    facts = [
        {"doc_id": "a", "page_no": 1, "metric": "毛利率指引下限", "period": "2025Q2",
         "entity": "中芯国际", "standard": "IFRS", "currency": "USD", "value": 19.0,
         "unit": "%", "quote": "19%-21%", "confidence": 1.0, "doc_type": "research_note"},
        {"doc_id": "b", "page_no": 1, "metric": "毛利率指引下限", "period": "2025Q2",
         "entity": "中芯国际", "standard": "IFRS", "currency": "USD", "value": 18.0,
         "unit": "%", "quote": "18%-20%", "confidence": 1.0, "doc_type": "research_note"},
    ]
    orch = _make_orch(facts=facts)
    out = orch.ask("2025Q2 毛利率指引")
    assert out["conflicts"], "冲突必须出现在最终输出（R7 差异必须显式）"
    assert out["conflicts"][0]["type"] == "数值冲突"
