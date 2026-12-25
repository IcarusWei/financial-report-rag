# -*- coding: utf-8 -*-
"""连通性自检：DeepSeek API（调试用）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rag.answer.generate import DeepSeekLLM  # noqa: E402

llm = DeepSeekLLM()
out = llm.chat_json('请输出JSON对象，包含键 ok，值为 true', temperature=0.1)
print("API OK:", out[:120])
