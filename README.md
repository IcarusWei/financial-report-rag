# 财报 RAG · 中芯国际（688981.SH / 00981.HK）

把「年度报告 + 券商研报 + 调研纪要」变成可追问、**每个数字都能点到页码**的对话式研究助手。

- 语料：9 份 PDF / 315 页（2024 年报 + 8 份研报/纪要），覆盖 2024A–2025Q1
- 核心不是"能答"，而是**答得可核验、不串口径、分清事实与预测、标注转述差异**

## 架构

```
PDF 9份 ──解析(PyMuPDF)──► 页级文本块 + 表格单元格 + 槽位化facts
                                        │
用户问题 ─► 意图/槽位解析 ─► 混合召回(向量+BM25, RRF) ─► 重排top8(同文档≤2)
                                        │
                              按文档分组 ─► 差异检测 ─► 受约束生成(JSON, 温度0.1)
                                        │
                              三道闸门（无引用即丢 / 引用回查≥0.9 / 数值校验±0.5%）
                                        │
                              SSE 流式输出 + 引用页PNG（/api/cite）
```

四层职责：**解析层**产出带页码的原子；**索引层**维护向量/BM25/facts；**编排层**做槽位对齐、
分文档召回与差异判定；**生成层**只在给定证据内组织语言，不负责找数。

## 产品规则（R1–R7）

| 编号 | 规则 |
|---|---|
| R1 | 引用强制：每条事实性陈述附文档名与页码，无法定位页码的内容不输出 |
| R2 | 口径不合并：IFRS/A股准则、美元/人民币分组并列，禁止取平均 |
| R3 | 时效标签：优先最新文档，早期文档标注报告日期（>90天提示过时） |
| R4 | 预测不称事实：券商预测标注「机构+日期+预测」，与公司口径分开 |
| R5 | 拒答边界：投资建议、语料外期间（>2025-05）一律拒答 |
| R6 | 计算可复现：派生数值给出算式与来源页码 |
| R7 | 差异必须显式：同一槽位多文档不一致时并排展示一手与二手 |

## 项目结构

```
rag/
├─ ingest/   parse.py(解析/元数据) chunk.py(切块/去噪) table.py(表格对齐)
│            facts.py(槽位化) seed_facts.py(人工核验基线) embed.py(BGE-M3)
│            build.py(离线建库入口)
├─ retrieve/ intent.py(意图/槽位/短路) hybrid.py(向量+BM25+RRF) rerank.py(重排/分组)
├─ answer/   conflict.py(差异检测+采信分) generate.py(受约束生成)
│            gates.py(三道闸门) render.py(时效标签)
├─ api/      main.py(FastAPI: POST /api/ask SSE, GET /api/cite/{doc}/{page})
├─ eval/     gold.jsonl(107题金标) eval.py(指标) run_eval.py(评测运行器)
├─ orchestrator.py  9步问答编排
└─ web/      app.py(Streamlit 演示前端)
tests/       68 个单元测试 + 9 个 BDD 场景集成测试
```

## 快速开始

### 0. 环境要求

- Python 3.11、PostgreSQL 16+（本机服务或便携版均可，端口默认 5433）
- BGE-M3 约 2.3GB、bge-reranker 约 1.1GB（首次运行自动下载，可用 `HF_ENDPOINT=https://hf-mirror.com` 加速）
- DeepSeek API Key

### 1. 安装与配置

```bash
py -3.11 -m venv .venv
.venv\Scripts\activate          # Windows；Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # 填入 RAG_DS_API_KEY
```

数据库（以本机 PostgreSQL 为例）：

```sql
CREATE USER rag WITH LOGIN;     -- 本地信任认证可不设密码
CREATE DATABASE finrag OWNER rag;
```

### 2. 放入语料

将 9 份 PDF 放入 `source_datas/`（见下方语料清单）。PDF 含文本层，无需 OCR。

### 3. 建库（离线，一次性）

```bash
python -m rag.ingest.build       # 解析→切块→向量化→facts，按 doc_id 幂等重跑
```

### 4. 启动服务

```bash
uvicorn rag.api.main:app --port 8000     # API（SSE）
streamlit run rag/web/app.py             # 前端（新终端）
```

### 5. 测试与评测

```bash
pytest tests/ -m "not integration"   # 68 个单元测试
pytest tests/integration -v          # 9 个 BDD 场景（需先建库）
python -m rag.eval.run_eval          # 107 题金标集四项指标
```

## 评测指标（产品 Spec 目标 vs 实测）

实测报告由 `python -m rag.eval.run_eval` 生成（105 题金标，DeepSeek 真实生成，2025-12-25）：

| 指标 | 目标 | 实测 | 达标 |
|---|---|---|---|
| 数值答案准确率 | ≥90% | **100%** | ✅ |
| 口径标注正确率 | ≥95% | **95.24%** | ✅ |
| 差异判定正确率 | ≥85% | **86.67%** | ✅ |
| 拒答触发正确率 | ≥90% | **100%** | ✅ |
| 引用可核验率 | 100% | 闸门2 强制：quote 与页文本模糊匹配 ≥0.9，未通过即降级"部分未验证" | ✅ |

另有：9 个 BDD 场景集成测试全通过（`tests/integration/test_bdd.py`）、68 个单元测试全通过。

## 关键实现说明

- **页码双轨**：`printed_page_no`（印刷页）与 `page_no`（PDF 物理页）并存，引用展示"印刷页 p.X（PDF 第 Y 页）"（两者相差 1–3 页）。
- **存储适配**：spec 原方案为 PostgreSQL + pgvector；本仓库在无 Docker 环境下用便携版 PostgreSQL，向量列存 bytea（float32），500 块语料做**全表精确余弦**——spec 明确允许（"500 条向量不建 HNSW，全表精确检索已够"）。
- **噪声三过滤**：研报末 4 页免责声明整页丢弃；重复行（>50% 页面出现）剔除；水印短行（<6字无标点）删除。
- **表格列错位修复**：find_tables 实测列错位，三步后处理（丢空列 → 表头年份 x 中心就近归列 → 表级单位继承）；仍失败降级 confidence=0.5 且不参与派生计算（R6）。
- **差异检测**：采信分 = 来源权重（公告3.0/纪要2.5/研报1.0）+ 0.5×(同值来源数−1)；R2（口径不同并列）优先于 R7。
- **三道闸门**：无引用即丢 → 引用回查（rapidfuzz ≥0.9）→ 数值校验（±0.5%，重生成 1 次后仍失败改写为"未在语料中找到可核验出处"）。

## 语料清单（`source_datas/`，不入库）

| 文档 | 类型 | 发布日期 |
|---|---|---|
| 中芯国际2024年年度报告（222页） | annual_report | 2025-03 |
| 中芯国际机构调研纪要（22页） | minutes | 2025-05-09 |
| 光大证券 1Q25 业绩点评 | research_note | 2025-05-11 |
| 兴证国际 季度盈利低于预期 | research_note | 2025-05-12 |
| 国信证券 工业与汽车触底反弹 | research_note | 2025-05-11 |
| 中原证券 产能利用率显著提升 | research_note | 2025-05-16 |
| 东方证券 产能利用率提升 | research_note | 2025-05-09 |
| 上海证券 深度研究报告 | research_note | 2025-04-21 |
| 华泰证券 上调港股目标价 | research_note | 2025-02-15 |

## License

仅供学习研究使用，不构成任何投资建议。
