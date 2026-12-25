"""API 与渲染层单测（技术 Spec 第 5/8 节、TDD 第 5 节接口契约）。

验收断言：
1. POST /api/ask 以 SSE 返回三段事件：evidence → token(s) → done；
2. done.claims 结构 = {answer, claims:[{text, citations:[{doc_id,page_no,quote}]}], conflicts, refusal, confidence}；
3. refuse 意图短路：不产生 evidence 事件，refusal 非空；
4. 两路检索全空 → 回答"语料中未找到"，不生成；
5. GET /api/cite/{doc_id}/{page} 返回该页 PNG。
"""
import json
import pytest
from fastapi.testclient import TestClient

from rag.api.main import create_app


class StubOrchestrator:
    """桩编排器：按输入返回固定结构，不依赖数据库与 LLM。"""

    def __init__(self, result=None):
        self._result = result or {
            "answer": "2025Q1 毛利率（IFRS）为 22.5%。",
            "claims": [{
                "text": "2025Q1 毛利率（IFRS）为 22.5%",
                "citations": [{"doc_id": "jyd_20250509", "page_no": 7, "quote": "毛利率为22.5%"}],
            }],
            "conflicts": [],
            "refusal": None,
            "confidence": 0.82,
        }
        self.asked = []

    def ask(self, question, **kw):
        self.asked.append(question)
        done_claims = {k: v for k, v in self._result.items() if k != "confidence"}
        yield from [
            ("evidence", {"chunks": [{"doc_id": "jyd_20250509", "page_no": 7,
                                      "snippet": "一季度毛利率为22.5%"}], "conflicts": []}),
            ("token", {"text": "2025Q1 毛利率"}),
            ("token", {"text": "（IFRS）为 22.5%。"}),
            ("done", {"claims": done_claims, "verified": "full",
                      "confidence": self._result.get("confidence", 0.5)}),
        ]


@pytest.fixture()
def client():
    app = create_app(orchestrator=StubOrchestrator())
    return TestClient(app)


def _sse_events(resp):
    """解析 SSE 文本为 (event, data) 列表。"""
    events = []
    for block in resp.text.strip().split("\n\n"):
        ev, data = None, None
        for line in block.split("\n"):
            if line.startswith("event: "):
                ev = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        events.append((ev, data))
    return events


def test_ask_sse_event_sequence(client):
    resp = client.post("/api/ask", json={"question": "2025Q1 毛利率是多少"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    evs = _sse_events(resp)
    assert [e[0] for e in evs] == ["evidence", "token", "token", "done"]


def test_ask_done_contract_shape(client):
    resp = client.post("/api/ask", json={"question": "2025Q1 毛利率是多少"})
    done = _sse_events(resp)[-1][1]
    assert set(done.keys()) == {"claims", "verified", "confidence"}
    claim = done["claims"]["claims"][0] if isinstance(done["claims"], dict) else done["claims"][0]
    cit = claim["citations"][0]
    assert {"doc_id", "page_no", "quote"} <= set(cit.keys())


def test_refusal_short_circuit_no_evidence():
    """refuse 意图：直接返回拒答模板，无 evidence/token 事件。"""
    orch = StubOrchestrator(result={"answer": "", "claims": [], "conflicts": [],
                                    "refusal": "投资建议类问题不在回答范围内", "confidence": 1.0})

    def ask(question, **kw):
        yield ("done", {"refusal": "投资建议类问题不在回答范围内"})

    orch.ask = ask
    app = create_app(orchestrator=orch)
    client = TestClient(app)
    resp = client.post("/api/ask", json={"question": "现在能不能买中芯国际"})
    evs = _sse_events(resp)
    assert [e[0] for e in evs] == ["done"]
    assert evs[0][1]["refusal"]


def test_no_evidence_returns_not_found_without_generation():
    """两路检索全空 → "语料中未找到"，不调用生成。"""

    class EmptyOrch(StubOrchestrator):
        def ask(self, question, **kw):
            yield ("done", {"claims": [], "verified": "full",
                            "answer": "语料中未找到相关内容。", "refusal": None,
                            "confidence": 0.0})

    app = create_app(orchestrator=EmptyOrch())
    client = TestClient(app)
    resp = client.post("/api/ask", json={"question": "毫不相干的问题"})
    done = _sse_events(resp)[-1][1]
    assert "语料中未找到" in done["answer"]


def test_cite_endpoint_returns_png():
    app = create_app(orchestrator=StubOrchestrator())
    app.state.page_png_provider = lambda doc_id, page: b"\x89PNG\r\n\x1a\nfake"
    client = TestClient(app)
    resp = client.get("/api/cite/jyd_20250509/7")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.content.startswith(b"\x89PNG")
