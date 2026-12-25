"""受约束生成（技术 Spec 5 步骤⑥、第 6 节生成契约）。

生成层只负责在给定证据内组织语言，不负责找数：
- JSON 模式、温度 0.1；
- prompt 显式注入"不得推断未给出的数字"；
- 非法 JSON / 超时 → 重试 1 次，再失败返回证据列表 + 说明（降级，不抛错）。
"""
import json

from rag.config import DS_API_KEY, DS_BASE_URL, DS_MODEL

CONTRACT_KEYS = ("answer", "claims", "conflicts", "refusal", "confidence")

SYSTEM_PROMPT = (
    "你是财报研究助手。严格遵守：\n"
    "1. 不得推断未给出的数字，不得编造任何数值；\n"
    "2. 每条事实性陈述必须附引用 {doc_id, page_no, quote}，quote 必须逐字来自证据原文；\n"
    "3. 同一指标多口径（IFRS/A股准则、美元/人民币）分组并列，不合并、不取平均；\n"
    "4. 券商预测必须标注机构与报告日期，不得表述为公司口径；\n"
    "5. 只输出 JSON：{answer, claims:[{text, citations:[{doc_id,page_no,quote}]}], "
    "conflicts:[{type, preferred, others}], refusal, confidence}。"
)


def build_prompt(question: str, evidence_blocks: list, conflicts: list) -> str:
    """构造受约束 prompt：证据带 doc_id/page_no/text，冲突显式传入。"""
    lines = [f"用户问题：{question}", "", "检索证据（每块含 doc_id/page_no）："]
    for i, b in enumerate(evidence_blocks, 1):
        lines.append(f"[{i}] doc_id={b.get('doc_id')} page_no={b.get('page_no')}")
        lines.append(f"    {b.get('text', '')}")
    if conflicts:
        lines.append("")
        lines.append("已知差异（必须显式呈现，不得静默择一）：")
        lines.append(json.dumps(conflicts, ensure_ascii=False))
    lines.append("")
    lines.append("要求：不得推断未给出的数字；每个数字都必须来自上方证据原文。")
    return "\n".join(lines)


class DeepSeekLLM:
    """DeepSeek（OpenAI 兼容）JSON 生成客户端。"""

    def __init__(self, api_key: str = None, base_url: str = None, model: str = None):
        self.api_key = api_key or DS_API_KEY
        self.base_url = base_url or DS_BASE_URL
        self.model = model or DS_MODEL

    def chat_json(self, prompt: str, temperature: float = 0.1) -> str:
        """调用 chat.completions（JSON 模式），返回原始文本。"""
        from openai import OpenAI
        client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        resp = client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": SYSTEM_PROMPT},
                      {"role": "user", "content": prompt}],
            temperature=temperature,
            response_format={"type": "json_object"},
        )
        return resp.choices[0].message.content


class Generator:
    """受约束生成器：温度 0.1、JSON 契约、失败重试 1 次后降级。"""

    MAX_ATTEMPTS = 2   # 首次 + 重试 1 次

    def __init__(self, llm=None):
        self.llm = llm  # 需提供 chat_json(prompt, temperature) -> str

    def generate(self, question: str, evidence_blocks: list, conflicts: list) -> dict:
        prompt = build_prompt(question, evidence_blocks, conflicts)
        last_err = None
        for _ in range(self.MAX_ATTEMPTS):
            try:
                raw = self.llm.chat_json(prompt, temperature=0.1)
                data = json.loads(raw)
                out = {k: data.get(k) for k in CONTRACT_KEYS}
                if out["confidence"] is None:
                    out["confidence"] = 0.5
                out["fallback"] = False
                return out
            except Exception as e:               # 非法 JSON / 超时 / 网络错误
                last_err = e
        # 降级：返回证据列表 + 说明，不抛错（TDD 6 降级表）
        return {
            "answer": "未能生成受约束答案（生成器异常：%s）。以下为可核验的检索证据。" % type(last_err).__name__,
            "claims": [], "conflicts": conflicts, "refusal": None,
            "confidence": 0.0, "fallback": True, "evidence": evidence_blocks,
        }
