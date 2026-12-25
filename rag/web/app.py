"""Streamlit 演示前端：对话式问答 + 引用面板 + 差异对比面板。

启动：streamlit run rag/web/app.py（需先建库并启动 API 或直连编排器）。
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

import streamlit as st  # noqa: E402
import requests  # noqa: E402

API_BASE = os.getenv("RAG_API_BASE", "http://localhost:8000")

st.set_page_config(page_title="财报 RAG · 中芯国际", page_icon="📊", layout="wide")
st.title("📊 财报 RAG · 中芯国际（688981.SH / 00981.HK）")
st.caption("语料：2024 年报 + 8 份研报/纪要（2024A–2025Q1）。每个数字都可点回原文页。")


def call_ask(question: str) -> dict:
    """POST /api/ask（SSE），聚合三段事件为 dict。"""
    result = {"evidence": [], "conflicts": [], "tokens": [], "done": None}
    with requests.post(f"{API_BASE}/api/ask", json={"question": question},
                       stream=True, timeout=120) as resp:
        event, data = None, None
        for raw in resp.iter_lines(decode_unicode=True):
            if raw is None:
                continue
            if raw.startswith("event: "):
                event, data = raw[7:], None
            elif raw.startswith("data: ") and event:
                payload = json.loads(raw[6:])
                if event == "evidence":
                    result["evidence"] = payload.get("chunks", [])
                    result["conflicts"] = payload.get("conflicts", [])
                elif event == "token":
                    result["tokens"].append(payload.get("text", ""))
                elif event == "done":
                    result["done"] = payload
    return result


# 会话历史
if "history" not in st.session_state:
    st.session_state.history = []

question = st.chat_input("例如：25Q1 毛利率是多少？各家对 2025 年净利的预测？")
for role, content in st.session_state.history:
    with st.chat_message(role):
        st.markdown(content)

if question:
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        try:
            res = call_ask(question)
        except Exception as e:
            st.error(f"API 未启动（{e}）。请先运行 uvicorn rag.api.main:app --port 8000")
            st.stop()
        done = res["done"] or {}
        done_claims = done.get("claims") or {}
        answer = done_claims.get("answer") if isinstance(done_claims, dict) else None
        text = answer or "".join(res["tokens"])
        refusal = (done_claims or {}).get("refusal") if isinstance(done_claims, dict) else done.get("refusal")

        if refusal:
            st.warning(f"🚫 {refusal}")
        else:
            st.markdown(text or "（无回答）")
            verified = done.get("verified", "full")
            if verified == "partial":
                st.info("⚠️ 部分未验证：部分陈述未能回查到原文页码")
            # 引用面板
            claims = (done_claims or {}).get("claims") or []
            if claims:
                st.subheader("📎 引用（点开看原页）")
                for i, c in enumerate(claims):
                    for j, cit in enumerate(c.get("citations", [])):
                        key = f"cite_{i}_{j}"
                        label = f"{cit['doc_id'][:20]}… · 第 {cit['page_no']} 页：{cit.get('quote', '')[:36]}"
                        with st.expander(label):
                            st.caption(c.get("text", ""))
                            st.caption(f"原文：{cit.get('quote', '')}")
                        _ = key
            # 差异面板
            conflicts = res.get("conflicts") or []
            if conflicts:
                st.subheader("⚔️ 差异检测（对比模式）")
                for cf in conflicts:
                    st.markdown(f"**{cf['type']}** — {cf.get('hint', '')}")
                    pref = cf.get("preferred")
                    if pref:
                        st.markdown(f"- ✅ 采信：{pref.get('doc_id', '')[:24]} · 第 {pref.get('page_no')} 页：{pref.get('quote', '')[:60]}")
                    for o in cf.get("others", []):
                        st.markdown(f"- ⚠️ {o.get('doc_id', '')[:24]} · 第 {o.get('page_no')} 页：{o.get('quote', '')[:60]}（{o.get('tag', '')}）")
            # 证据 + 时效
            evidence = res.get("evidence") or []
            if evidence:
                st.subheader("🔎 证据块")
                for e in evidence:
                    stale = e.get("staleness") or ""
                    st.caption(f"{e['doc_id'][:26]} · PDF 第 {e['page_no']} 页 · {stale}")
    st.session_state.history.append(("user", question))
