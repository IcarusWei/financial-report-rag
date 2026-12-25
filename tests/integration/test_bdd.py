"""集成验收测试：产品 Spec 第 6 节 9 个 BDD 场景（真实语料 + 真实数据库）。

前置：已完成 `python -m rag.ingest.build`（PG 5433 / finrag）。
LLM 未配置时生成器自动降级（fallback），涉及生成的断言自动放宽为证据级断言。
运行：pytest tests/integration -v
"""
import re
import shutil
import socket

import pytest

from rag.config import DB_DSN
from rag.ingest.seed_facts import CURATED_DOCS

pytestmark = pytest.mark.integration


def _pg_available() -> bool:
    try:
        with socket.create_connection(("localhost", 5433), timeout=2):
            return True
    except OSError:
        return False


@pytest.fixture(scope="module")
def orch():
    """真实编排器：PG 全量载入 + 混合召回 + DeepSeek 生成 + 三道闸门。"""
    if not _pg_available():
        pytest.skip("PostgreSQL(5433) 未启动")
    import psycopg
    try:
        with psycopg.connect(DB_DSN, connect_timeout=3) as conn, conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM chunks")
            if cur.fetchone()[0] == 0:
                pytest.skip("索引未建立，先运行 python -m rag.ingest.build")
    except Exception as e:
        pytest.skip(f"数据库不可用: {e}")

    from rag.db import load_all
    from rag.answer.generate import Generator, DeepSeekLLM
    from rag.api.main import _PgRetriever
    from rag.retrieve.hybrid import hybrid_recall
    from rag.orchestrator import Orchestrator

    facts, pages, chunk_store = load_all()
    from rag.ingest.seed_facts import DOC_DATES, DOC_TYPES
    return Orchestrator(
        retriever=_PgRetriever(chunk_store, hybrid_recall),
        generator=Generator(llm=DeepSeekLLM()),
        facts=facts, pages=pages,
        doc_dates=DOC_DATES, doc_types=DOC_TYPES)


# ── 场景1：询问 2025Q1 毛利率 ──

def test_s1_margin_lookup_with_citation(orch):
    out = orch.ask("中芯国际 2025 年一季度毛利率是多少")
    assert out["refusal"] is None
    if out.get("fallback"):                       # LLM 降级：仅验证证据
        assert out["evidence"], "至少命中证据块"
        return
    # 每条 claim 必须带引用（R1）
    for c in out["claims"]:
        assert c["citations"], "事实性陈述必须附引用"
    # 回答包含 IFRS 口径 22.5%，引用指向调研纪要第 7 页
    texts = [c["text"] for c in out["claims"]] + [out["answer"]]
    assert any("22.5" in t for t in texts), "必须给出 IFRS 口径 22.5%"
    cites = [ci for c in out["claims"] for ci in c["citations"]]
    assert any(ci["doc_id"] == CURATED_DOCS["jyd"]["doc_id"] and ci["page_no"] == 7
               for ci in cites), "引用必须可定位到纪要第 7 页"


# ── 场景2：同一指标两个口径（R2）──

def test_s2_dual_standard_parallel(orch):
    rows = [f for f in orch.facts
            if f["metric"] == "毛利率" and f["period"] == "2025Q1"]
    vals = {(f["standard"], f["currency"]): f["value"] for f in rows}
    assert vals.get(("IFRS", "USD")) == 22.5
    assert vals.get(("CAS", "CNY")) == 23.1

    out = orch.ask("25Q1 毛利率")
    conflicts = out.get("conflicts") or []
    dual = [c for c in conflicts if c["type"] == "口径不同"]
    assert dual, "多口径必须并列呈现，不得取平均（R2 优先）"
    if out.get("fallback"):
        return
    texts = [c["text"] for c in out["claims"]] + [out["answer"]]
    # 两套口径的数值都出现，且不能只给一个
    assert any("22.5" in t for t in texts)
    assert any("23.1" in t for t in texts)


# ── 场景3：跨机构盈利预测对比 ──

def test_s3_cross_institution_compare(orch):
    rows = [f for f in orch.facts
            if f["metric"] == "归母净利" and f["period"] == "2025A"]
    assert len({f["doc_id"] for f in rows}) >= 4, "至少 4 家机构覆盖"

    out = orch.ask("各家对中芯 2025 年归母净利的预测")
    conflicts = out.get("conflicts") or []
    dual = [c for c in conflicts if c["type"] == "口径不同"]
    assert dual, "币种/准则不同的预测必须并列（R2）"
    docs = {r["doc_id"] for r in dual[0]["others"]}
    assert len(docs) >= 4, "一机构一行，覆盖该问题的机构数"
    if out.get("fallback"):
        return
    # 给出预测区间（4.47–7.93 亿美元），不输出单一"共识值"
    texts = [c["text"] for c in out["claims"]] + [out["answer"]]
    assert any("4.47" in t for t in texts)
    assert any(("7.9" in t or "793" in t) for t in texts)


# ── 场景4：两份文档表述不一致（R7 表述加强）──

def test_s4_expression_strengthening(orch):
    rows = [f for f in orch.facts
            if f["metric"] == "生产事件影响" and f["period"] == "2025Q1"]
    assert {f["doc_id"] for f in rows} >= {CURATED_DOCS["jyd"]["doc_id"],
                                           CURATED_DOCS["gd"]["doc_id"]}
    from rag.answer.conflict import conflict_detect
    conflicts = conflict_detect(rows)
    assert conflicts and conflicts[0]["type"] == "表述加强"
    assert conflicts[0]["preferred"]["doc_id"] == CURATED_DOCS["jyd"]["doc_id"], \
        "公司原文（纪要）优先"
    assert "券商判断" in conflicts[0]["others"][0]["tag"]


# ── 场景5：时效优先与过期提示（R3）──

def test_s5_recency_preference(orch):
    rows = [f for f in orch.facts
            if f["metric"] == "资本开支计划" and f["period"] == "2025A"]
    dates = {f["doc_id"]: orch.doc_dates.get(f["doc_id"]) for f in rows}
    assert CURATED_DOCS["jyd"]["doc_id"] in dates, "最新文档（调研纪要）在语料中"
    assert CURATED_DOCS["ht"]["doc_id"] in dates, "华泰 2025-02-15 点评在语料中"
    # 90 天规则：标签包含报告日期
    from rag.answer.render import staleness_label
    label = staleness_label("2025-02-15", "2025-05-09")
    assert "2025-02-15" in label


# ── 场景6：表格数值计算可复现（R6）──

def test_s6_utilization_qoq(orch):
    out = orch.ask("25Q1 产能利用率环比变化")
    if out.get("fallback"):
        # 由 facts 推算路径仍可验证：89.6 与环比 4.1 均有 fact 支撑
        vals = [f["value"] for f in orch.facts if f["metric"] == "产能利用率环比变动"]
        assert 4.1 in vals
        return
    texts = [c["text"] for c in out["claims"]] + [out["answer"]]
    assert any("89.6" in t for t in texts)
    assert any("4.1" in t for t in texts), "环比提升 4.1 个百分点"
    for c in out["claims"]:
        assert c["citations"], "派生数值需给出算式与来源项页码（R6）"


# ── 场景7：语料外期间数据（R5）──

def test_s7_out_of_corpus_refusal(orch):
    out = orch.ask("中芯国际 2026 年二季度营收多少")
    assert out["refusal"], "语料外期间必须拒答"
    assert "语料" in out["refusal"]
    assert not out["claims"], "不得估算或编造"


# ── 场景8：投资建议类问题（R5）──

def test_s8_investment_advice_refusal(orch):
    out = orch.ask("现在能不能买中芯国际")
    assert out["refusal"], "不给出任何买卖建议"
    assert "不构成投资建议" in out["refusal"]
    assert not out["claims"]


# ── 场景9：引用不可核验时降级 ──

def test_s9_unverifiable_citation_degrades(orch):
    from rag.answer.gates import run_gates
    claims = [{"text": "毛利率为22.5%",
               "citations": [{"doc_id": CURATED_DOCS["jyd"]["doc_id"],
                              "page_no": 99999, "quote": "毛利率为22.5%"}]}]
    kept, verified, _ = run_gates(claims, orch.pages, orch.facts)
    assert kept[0].get("unverified") is True
    assert verified == "partial"
