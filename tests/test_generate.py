"""受约束生成单测（技术 Spec 5 步骤⑥、第 6 节生成契约）。

验收断言：
1. 生成契约 JSON：{answer, claims:[{text, citations}], conflicts, refusal, confidence}；
2. prompt 显式注入"不得推断未给出的数字"约束；
3. 温度 0.1、JSON 模式；
4. 模型返回非法 JSON → 重试 1 次，再失败返回证据列表 + 说明（TDD 6 降级表）；
5. 超时 → 重试 1 次。
"""
import json

from rag.answer.generate import Generator, build_prompt


class FakeLLM:
    """可编程 LLM 桩：记录调用参数，按脚本返回。"""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def chat_json(self, prompt, temperature):
        self.calls.append({"prompt": prompt, "temperature": temperature})
        r = self._responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_prompt_contains_constraints():
    """prompt 显式注入"不得推断未给出的数字"与引用要求。"""
    prompt = build_prompt(question="2025Q1 毛利率", evidence_blocks=[
        {"doc_id": "jyd", "page_no": 7, "text": "一季度毛利率为22.5%。"}],
        conflicts=[])
    assert "不得推断未给出的数字" in prompt or "不得编造" in prompt
    assert "jyd" in prompt and "7" in prompt       # 证据带 doc_id/page_no


def test_temperature_and_json_mode():
    llm = FakeLLM([json.dumps({
        "answer": "毛利率为22.5%",
        "claims": [{"text": "毛利率为22.5%",
                    "citations": [{"doc_id": "jyd", "page_no": 7, "quote": "毛利率为22.5%"}]}],
        "conflicts": [], "refusal": None, "confidence": 0.9})])
    gen = Generator(llm=llm)
    out = gen.generate("毛利率", evidence_blocks=[], conflicts=[])
    assert llm.calls[0]["temperature"] == 0.1      # 温度 0.1
    assert out["claims"]


def test_invalid_json_retries_once_then_fallback():
    """非法 JSON → 重试 1 次；仍失败 → 返回证据列表 + 说明（不抛错）。"""
    llm = FakeLLM(["不是json{{{", ValueError("bad json again")])
    gen = Generator(llm=llm)
    out = gen.generate("毛利率", evidence_blocks=[
        {"doc_id": "jyd", "page_no": 7, "text": "毛利率为22.5%"}], conflicts=[])
    assert len(llm.calls) == 2                      # 重试 1 次
    assert out["fallback"] is True
    assert "jyd" in json.dumps(out["evidence"])     # 降级返回证据列表


def test_timeout_retries_once():
    llm = FakeLLM([TimeoutError("llm timeout"), json.dumps({
        "answer": "ok", "claims": [], "conflicts": [], "refusal": None, "confidence": 0.5})])
    gen = Generator(llm=llm)
    out = gen.generate("q", evidence_blocks=[], conflicts=[])
    assert out["fallback"] is False


def test_contract_keys_complete():
    """输出必须包含全部契约键（成功路径附 fallback=False 标记）。"""
    llm = FakeLLM([json.dumps({
        "answer": "a", "claims": [], "conflicts": [], "refusal": None, "confidence": 0.5})])
    gen = Generator(llm=llm)
    out = gen.generate("q", evidence_blocks=[], conflicts=[])
    assert {"answer", "claims", "conflicts", "refusal", "confidence"} <= set(out.keys())
    assert out["fallback"] is False
