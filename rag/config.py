"""全局配置：路径、模型名、数据库连接（从环境变量 / .env 读取）。"""
import os
from pathlib import Path

# 尝试加载 .env（存在才加载，不强制）
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # pragma: no cover
    pass

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "source_datas"          # PDF 语料目录
DB_DSN = os.getenv("RAG_PG_DSN", "postgresql://rag:rag@localhost:5433/finrag")

# DeepSeek（OpenAI 兼容）生成模型
DS_API_KEY = os.getenv("RAG_DS_API_KEY", "")
DS_BASE_URL = os.getenv("RAG_DS_BASE_URL", "https://api.deepseek.com")
DS_MODEL = os.getenv("RAG_DS_MODEL", "deepseek-chat")

# 本地模型（BGE-M3 embedding + bge-reranker 重排）
EMBED_MODEL = os.getenv("RAG_EMBED_MODEL", "BAAI/bge-m3")
RERANK_MODEL = os.getenv("RAG_RERANK_MODEL", "BAAI/bge-reranker-v2-m3")

# 切块参数（技术 Spec 4.2）
CHUNK_TARGET = 500   # 目标 tokens
CHUNK_MIN = 400      # 下限
CHUNK_MAX = 600      # 上限
CHUNK_OVERLAP = 80   # 相邻块重叠

# 语料时间边界（产品 Spec：9 份文档覆盖 2024 年报至 2025 年 5 月）
CORPUS_CUTOFF = "2025-05"   # 语料截止期间，之后的期间一律拒答（R5）
STALE_DAYS = 90             # 引用 90 天前文档需提示"表述可能已过时"（R3）
