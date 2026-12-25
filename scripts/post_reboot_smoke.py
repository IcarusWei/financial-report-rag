# -*- coding: utf-8 -*-
"""重启后端到端冒烟验证：意图短路 + 检索 + 差异检测 + 受约束生成 + 三道闸门。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rag.db import load_all  # noqa: E402
from rag.answer.generate import Generator, DeepSeekLLM  # noqa: E402
from rag.api.main import _PgRetriever  # noqa: E402
from rag.retrieve.hybrid import hybrid_recall  # noqa: E402
from rag.orchestrator import Orchestrator  # noqa: E402
from rag.ingest.seed_facts import DOC_DATES, DOC_TYPES  # noqa: E402

facts, pages, chunk_store = load_all()
orch = Orchestrator(retriever=_PgRetriever(chunk_store, hybrid_recall),
                    generator=Generator(llm=DeepSeekLLM()),
                    facts=facts, pages=pages,
                    doc_dates=DOC_DATES, doc_types=DOC_TYPES)

# 1) 数值问答（走检索+生成+闸门）
out = orch.ask("中芯国际 2025 年一季度毛利率是多少")
assert out["refusal"] is None
texts = [c["text"] for c in out["claims"]] + [out["answer"]]
assert any("22.5" in t for t in texts), "数值问答应含 22.5%"
assert all(c["citations"] for c in out["claims"]), "每条 claim 必须带引用"
print("[1] 数值问答 OK | claims=%d | verified=%s" % (len(out["claims"]), out["verified"]))

# 2) 差异检测（规范冲突类型）
out2 = orch.ask("各家对中芯 2025 年归母净利的预测")
assert out2["conflicts"] and out2["conflicts"][0]["type"] == "口径不同"
print("[2] 差异检测 OK | type=%s" % out2["conflicts"][0]["type"])

# 3) 拒答短路
out3 = orch.ask("现在能不能买中芯国际")
assert out3["refusal"] and "不构成投资建议" in out3["refusal"]
print("[3] 拒答短路 OK")
print("SMOKE ALL PASS")
