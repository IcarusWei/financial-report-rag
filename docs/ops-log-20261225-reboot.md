# 运维日志 · 2026-12-25 系统重启与恢复验证

> 记录人：Trae Agent（财报 RAG 项目运维）
> 依据用户指令执行计划性重启，并完成恢复后验证。

## 1. 重启基本信息

| 项 | 内容 |
|---|---|
| 重启时间 | 2026-12-25 14:11 CST（`shutdown /r /t 20` 于 14:10:44 左右发出，14:11:44 系统关机） |
| 重启原因 | 用户指令：计划性系统重启（非故障处置） |
| 重启方式 | 标准软重启（未断电、未强制中断），系统自行完成关机→自检→启动 |
| 恢复验证时间 | 2026-12-25 14:42–14:50 CST |

## 2. 重启前收尾（14:10）

- ✅ 全部代码已提交并推送 GitHub（commit `6aef0df`），工作区 0 个未提交文件
- ✅ 评测报告 `eval_out/report.summary.json` 已落盘入库
- ✅ PostgreSQL 已优雅停止（`pg_ctl stop -m fast`），日志确认 "database system was shut down at 2026-12-25 14:11:44 CST"——正常关闭，无数据丢失风险

## 3. 恢复后验证结果

### 3.1 核心服务进程

| 服务 | 结果 |
|---|---|
| PostgreSQL 16.4（便携版，端口 5433） | ✅ 14:42:55 手动启动成功；pg.log 无 ERROR/FATAL，"ready to accept connections" |
| 数据完好性 | ✅ documents=9 / pages=315 / chunks=431 / facts=607，与重启前完全一致 |

### 3.2 核心业务功能冒烟（scripts/post_reboot_smoke.py）

| 用例 | 结果 |
|---|---|
| 数值问答（检索+DeepSeek 生成+三道闸门） | ✅ claims=14，verified=full，答案含 22.5%（IFRS 口径）且每条 claim 带引用 |
| 跨机构差异检测 | ✅ 规范冲突类型"口径不同"正常触发（R2） |
| 拒答短路（投资建议类） | ✅ 正确拒答并附"不构成投资建议"提示 |
| 单元测试回归 | ✅ 68 passed in 15.78s |

### 3.3 系统资源占用（验证时点）

| 资源 | 数值 | 评估 |
|---|---|---|
| CPU | ~0%（空闲） | ✅ 合理 |
| 内存 | 3.8 / 15.7 GB 可用 | ✅ 合理 |
| 磁盘（D 盘） | 已用 211.7 GB / 剩余 64.3 GB | ✅ 正常（剩余约 23%） |

## 4. 结论与业务通知

- **系统已恢复可用**：数据库服务正常、核心问答链路（检索→差异检测→生成→闸门）端到端通过、无异常日志。
- 相关使用方即日起可正常访问：
  - API：`uvicorn rag.api.main:app --port 8000`
  - 前端：`streamlit run rag/web/app.py`
- 遗留可选项：BGE-M3 向量回填（0/431 块，非验收必需），可用 `python -m scripts.backfill_embeddings` 随时后台执行。

## 5. 备注

- 便携版 PostgreSQL 不随系统自启，每次重启机器后需手动执行：
  `.\.pg\pgsql\bin\pg_ctl.exe -D ".pg\data" -o "-p 5433" -l ".pg\logs\pg.log" start`
- 本次验证脚本已入库：`scripts/post_reboot_smoke.py`（可复用为重启后标准冒烟流程）。
