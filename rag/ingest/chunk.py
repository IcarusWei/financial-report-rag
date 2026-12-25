"""文本切块与噪声过滤（技术 Spec 4.2 / TDD 4.1）。

三类必须过滤的噪声（语料实测）：
1. 研报末尾 3–4 页免责声明、分析师声明：页序号 >= 总页数-4 且命中关键词 → 整段丢弃；
2. 页眉页脚重复行：同一行出现在 >50% 页面 → 删；
3. 水印短行（<6 字、无标点，如"中庚基金"）→ 删。
"""
import re

from rag.config import CHUNK_TARGET, CHUNK_MIN, CHUNK_MAX, CHUNK_OVERLAP

# 免责声明页关键词（命中即视为噪声页）
_DISCLAIMER_KEYWORDS = ("免责声明", "分析师声明", "评级说明", "免责条款")
# 疑似水印/页脚的短行：无标点且很短
_PUNCT = re.compile(r"[，。；：、！？%．\.,;:!?\-—（）()]")


def count_tokens(text: str) -> int:
    """粗粒度 token 计数：中文字符按 1、英文按单词计 1。

    用于切块的目标区间控制（400–600），不追求与真实 tokenizer 一致。
    """
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    latin_words = re.findall(r"[A-Za-z0-9][A-Za-z0-9\.,%\-]*", text)
    return len(cjk) + len(latin_words)


def _is_watermark(line: str) -> bool:
    """短行（<6 字符）、无标点 → 视为水印/页脚噪声。"""
    s = line.strip()
    return 0 < len(s) < 6 and not _PUNCT.search(s)


def clean_pages(pages: list) -> tuple:
    """对 parse 产出的页列表做噪声过滤，返回 (干净页列表, 丢弃页号)。

    规则：
    - 尾部免责声明页整页丢弃；
    - 重复行（出现在 >50% 页面）整行删除；
    - 水印短行删除。
    """
    if not pages:
        return [], []
    total = len(pages)
    tail_start = total - 4  # 末 4 页起始下标（页序号 >= 总页数-4）

    kept, dropped = [], []
    for idx, p in enumerate(pages):
        text = p["text"] or ""
        is_tail = idx >= max(total - 4, 0)  # 按列表下标判断是否末尾 4 页
        if is_tail and any(kw in text for kw in _DISCLAIMER_KEYWORDS):
            dropped.append(p["page_no"])
            continue
        kept.append(p)

    # 重复行统计（页眉页脚：同一行出现在 >50% 页面，按全部输入页计）
    line_pages = {}
    for p in pages:
        for line in set(p["text"].splitlines()):
            s = line.strip()
            if s:
                line_pages.setdefault(s, set()).add(p["page_no"])
    repeated = {s for s, ps in line_pages.items() if len(ps) / max(total, 1) > 0.5}

    cleaned = []
    for p in kept:
        lines = []
        for line in p["text"].splitlines():
            s = line.strip()
            if not s or s in repeated or _is_watermark(s):
                continue
            lines.append(line)
        cleaned.append({**p, "text": "\n".join(lines)})
    return cleaned, dropped


def _split_sentences(text: str) -> list:
    """按句号/换行切句，保留标点。"""
    parts = re.split(r"(?<=[。！？；;\n])", text)
    return [p for p in (s.strip() for s in parts) if p]


class Chunker:
    """按"节标题 + 段落"切块：目标 400–600 tokens、overlap 80，每块携带 page_no。"""

    def __init__(self, target: int = CHUNK_TARGET, overlap: int = CHUNK_OVERLAP,
                 min_tokens: int = CHUNK_MIN, max_tokens: int = CHUNK_MAX):
        self.target = target
        self.overlap = overlap
        self.min_tokens = min_tokens
        self.max_tokens = max_tokens

    def chunk_pages(self, pages: list) -> list:
        """输入 parse 产出的页列表（含 doc_id/page_no/text），输出 chunk 列表。"""
        cleaned, _ = clean_pages(pages)
        chunks = []
        for p in cleaned:
            chunks.extend(self._chunk_one_page(p))
        return chunks

    def _chunk_one_page(self, page: dict) -> list:
        """单页内按句打包成 400–600 tokens 的块，相邻块带 overlap。"""
        sents = _split_sentences(page["text"])
        if not sents:
            return []
        out, cur, cur_tokens = [], [], 0

        def flush():
            nonlocal cur, cur_tokens
            if cur:
                text = "".join(cur)
                out.append({"doc_id": page["doc_id"], "page_no": page["page_no"],
                            "printed_page_no": page.get("printed_page_no"),
                            "kind": "text", "text": text,
                            "tokens": count_tokens(text)})

        for s in sents:
            t = count_tokens(s)
            if cur_tokens + t > self.max_tokens and cur_tokens >= self.min_tokens:
                flush()
                # overlap：把上一块结尾约 overlap tokens 拼到下一块开头
                tail = "".join(cur)
                overlap_text = tail[-self.overlap * 2:] if count_tokens(tail) > self.overlap else tail
                cur, cur_tokens = [overlap_text], count_tokens(overlap_text)
            cur.append(s)
            cur_tokens += t
        flush()
        return out
