# 财报 RAG · 技术设计文档（TDD）v0.1

> 上游：《产品 Spec》（R1–R7、9 个 BDD 场景）、《技术 Spec v0.1》（架构与选型）。本文只写"怎么落地"：表结构、接口、函数、异常、测试点。

**三个先约定好的词**：**结构化事实** = 一行记录一个指标在一个期间的一个值（带口径、币种、页码）；**引用回查** = 拿答案里的话回原文页逐字比对；**闸门** = 答案出给用户前必须通过的检查。

## 1. 模块划分

```
rag/
├─ ingest/   parse.py  chunk.py  table.py  facts.py  build.py   # 离线，跑一次
├─ retrieve/ intent.py  hybrid.py  rerank.py                     # 在线
├─ answer/   conflict.py  generate.py  gates.py  render.py       # 在线
├─ api/      main.py                                             # FastAPI
├─ eval/     gold.jsonl  eval.py
└─ web/      app.py                                              # Streamlit
```

| 模块 | 一句话职责 | 输入 → 输出 |
|---|---|---|
| `ingest.parse` | 读 PDF、识别元数据、丢噪声、存页 | PDF → `documents` + `pages` |
| `ingest.chunk` | 文本切块、向量化 | `pages` → `chunks` |
| `ingest.table` | 表格对齐、抽单元格 | 表格 → 单元格行 |
| `ingest.facts` | 单元格/正文 → 结构化事实 | → `facts` |
| `retrieve.hybrid` | 向量 + 关键词双路召回并融合 | 问题 → 30 个块 |
| `retrieve.rerank` | 精排取 8 | 30 → 8 |
| `answer.conflict` | 差异检测与采信打分 | facts → `conflicts` |
| `answer.generate` | 受约束生成 JSON | 证据 + conflicts → JSON |
| `answer.gates` | 三道闸门 | JSON → 校验后 JSON |

## 2. 数据库（PostgreSQL + pgvector）

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
  doc_id text PRIMARY KEY, org text NOT NULL,
  doc_type text NOT NULL,            -- annual_report | research_note | minutes
  publish_date date NOT NULL, period_covered text NOT NULL,   -- 2024A | 2025Q1
  standard text NOT NULL, currency text NOT NULL,             -- IFRS|CAS / USD|CNY
  page_count int NOT NULL, file_path text NOT NULL);

CREATE TABLE pages (
  doc_id text REFERENCES documents, page_no int NOT NULL,   -- PDF 物理页
  printed_page_no int,                                      -- 纸面印刷页码
  text text NOT NULL, has_table bool NOT NULL DEFAULT false,
  PRIMARY KEY (doc_id, page_no));

CREATE TABLE chunks (
  chunk_id bigserial PRIMARY KEY, doc_id text NOT NULL, page_no int NOT NULL,
  kind text NOT NULL,                -- text | table
  text text NOT NULL, tsv tsvector, embedding vector(1024));

CREATE TABLE facts (
  fact_id bigserial PRIMARY KEY, doc_id text NOT NULL, page_no int NOT NULL,
  metric text NOT NULL, period text NOT NULL, entity text NOT NULL DEFAULT '中芯国际',
  standard text NOT NULL, currency text NOT NULL, value numeric NOT NULL,
  unit text NOT NULL, quote text NOT NULL, confidence numeric NOT NULL DEFAULT 1.0);

CREATE INDEX ON chunks USING gin (tsv);
-- 500 条向量不建 HNSW，全表精确检索已够；数据上万再加下面这行：
-- CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops);
```

| 字段 | 为什么要它 |
|---|---|
| `pages.printed_page_no` | 引用要显示"印刷页 p.X（PDF 第 Y 页）"，两者差 1–3 页 |
| `chunks.tsv` | 关键词检索列，防"归母净利润"被当"净利润" |
| `facts.quote` | 回查原文用的原话片段，R1 的根 |
| `facts.confidence` | <0.6 的行不参与派生计算（守 R6） |
| `facts.value numeric` | 金额不能用浮点，0.5% 容差比对也要它 |

## 3. 一次问答的流程

| 步 | 函数 | 做什么 | 失败时 |
|---|---|---|---|
| 1 | `parse_intent` | 输出 `{intent, metric, period}`；intent ∈ lookup / compare / explain / refuse | 解析不出 → 按 `explain` 走全文检索 |
| 2 | 短路判断 | 投资建议、语料外期间（>2025-05）直接返回拒答模板 | — |
| 3 | `hybrid_recall` | 向量 top-30 + `tsv` top-30，RRF 融合成 30 | 单路为空用另一路 |
| 4 | `rerank` | bge-reranker 取 8，同文档 ≤2 块 | 重排超时降级为 RRF 原序取 8 |
| 5 | `group_by_doc` | 每文档只留最佳块，一文档一证据位 | — |
| 6 | `conflict_detect` | 查 `facts`，按 (metric, period) 聚合，见 4.3 | 无多值 → `conflicts=[]` |
| 7 | `generate` | JSON 模式、温度 0.1，证据里带上 `doc_id/page_no/quote` 与冲突 | 超时重试 1 次，再失败返回证据列表 + 说明 |
| 8 | `gates` | 三道闸门，见 4.4 | 不过就降级，不静默放行 |
| 9 | `render` | SSE 流式推给前端，引用可点 | — |

## 4. 核心实现

### 4.1 切块与噪声（`ingest`）

按"节标题 + 段落"切，400–600 tokens、overlap 80，每块记 `page_no`。三个必须过滤的坑（实测）：

- 研报末 3–4 页免责声明、分析师声明：按"页序号 ≥ 总页数−4 且命中关键词"整段删；
- 页眉页脚重复行：同一行出现在 >50% 页面即删；
- 水印："中庚基金"这类短行（<6 字、无标点）进黑名单删。

### 4.2 表格对齐（`ingest.table`）

`page.find_tables()` 实测会**列错位**（光大损益表"主营收入"行抽成 `6,322 | '' | 8,030`）。三步修：

1. 丢全空列；
2. 表头的年份（`2023/2024/2025E…`）取 x 中心，单元格按 x 中心就近归列；
3. 表首"（单位：百万美元）"提升为表级属性，整表继承。

仍抽不出 → 转"表内文本 + LLM 抽结构"，`confidence=0.5`，**不参与任何计算**。

### 4.3 差异检测（`answer.conflict`）

```python
rows = facts.filter(metric=m, period=p)          # 同一指标同一期间
if len({r.standard for r in rows}) > 1 or len({r.currency for r in rows}) > 1:
    return "口径不同"                             # 并列，不比较（R2 优先）
if (max(v) - min(v)) / max(v) > 0.01:
    score(r) = W[r.doc_type] + 0.5 * (同值源数 - 1)   # W: 公告3.0 纪要2.5 研报1.0
    return "数值冲突", 按 score 降序取首选
if 一手含("可能","预计","不能确定","逐步") and 二手含("将","已","有效","确定"):
    return "表述加强", 采信一手，二手标"券商判断"
```

两个已验证样例必须写进测试：毛利率指引 19–21%（2 源）vs 18–20%（1 源）→ 取前者并提示疑为季度错配；"3–5 个月" vs "3Q 有效解决" → 采信纪要原文。

### 4.4 三道闸门（`answer.gates`）

```python
for claim in claims:
    if not claim.citations:                      # 闸门1 无引用即丢
        drop(claim); continue
    for c in claim.citations:                    # 闸门2 引用回查
        if fuzz.partial_ratio(c.quote, pages[c.doc_id, c.page_no].text) < 90:
            claim.unverified = True
    for n in extract_numbers(claim.text):        # 闸门3 数值校验
        if not hit(n, page_text, facts, tol=0.005):
            retry_once_with_stricter_prompt(claim)
            if still_miss: claim.text = "未在语料中找到可核验出处"
```

任一 claim 被标 `unverified` → 整答 `verified="partial"`，前端显示"部分未验证"。

## 5. 接口契约

**`POST /api/ask`** — 入参 `{"question": "...", "as_of": null, "doc_scope": null}`；SSE 返回三段事件：

```
event: evidence   data: {"chunks":[{"doc_id","page_no","snippet"}],"conflicts":[...]}
event: token      data: {"text":"..."}
event: done       data: {"claims":[...],"verified":"full|partial","confidence":0.82}
```

`done` 里的 `claims` 结构（也是 `generate` 的返回契约）：

```json
{"answer":"…","claims":[{"text":"…","citations":[{"doc_id":"jyd_20250509","page_no":7,"quote":"毛利率为22.5%"}]}],
 "conflicts":[{"type":"表述加强","preferred":"…","others":["…"]}],"refusal":null,"confidence":0.82}
```

**`GET /api/cite/{doc_id}/{page}`** → 该页 PNG，前端点引用时弹原页图。

## 6. 异常、降级与幂等

| 场景 | 处理 |
|---|---|
| 表格抽不出 | `confidence=0.5`，只做展示，不参与计算 |
| 检索两路都空 | 回答"语料中未找到"，不生成 |
| 重排/生成超时 | 重排退化 RRF 原序；生成重试 1 次，再失败返回证据列表 |
| 数字校验不过 | 重生成 1 次；仍不过改写为"未找到可核验出处" |
| 同一问题重复问 | 问题级语义缓存，key = 归一化后的问句哈希，命中直接返回 |
| 重跑 `build.py` | 按 `doc_id` 先删（documents/pages/chunks/facts 级联）再插，可重复执行 |
| 引用页不存在 | 该 claim 直接标 unverified，不抛错 |

## 7. 测试点清单

| 层级 | 用例 | 断言 |
|---|---|---|
| 单测·切块 | 任意块 | 400–600 tokens；`page_no` 非空；不含"免责声明""中庚基金" |
| 单测·表格 | 光大损益表 | 主营收入 2024 = 8030；单位 = 百万美元 |
| 单测·事实 | 纪要第 7 页 | 抽到毛利率=22.5、period=2025Q1、standard=IFRS |
| 单测·差异 | 19–21 vs 18–20 | 判"数值冲突"，首选 19–21 |
| 单测·差异 | 3–5 个月 vs 3Q 有效解决 | 判"表述加强"，首选纪要 |
| 单测·闸门 | 无引用 claim | 被删除；quote 匹配 <90 → 标 unverified |
| 单测·数值 | claim 含 22.5 | 在页文本或 facts 命中；改写 21.5 → 不通过 |
| 集成 | 产品 Spec 第 6 节 9 个场景 | 逐条通过 |
| 集成 | 口径题 | 22.5 与 23.10 同答并列，不平均 |
| 评测 | 100 题金标 | 数值 ≥90%、口径 ≥95%、差异 ≥85%、拒答 ≥90% |
| 回归 | 基线对照 | 纯向量 top-4 vs 本方案，差值写进 README |

## 8. 未决

- 差异面板形态（左右分栏 / 上下折叠）待 UI 阶段定，不影响判定逻辑。
- `parse_intent` 先做规则，规则覆盖率不够再上小分类模型。
- 印刷页码目前靠年报脚注规则提取，若解析失败则回退只显示 PDF 页。