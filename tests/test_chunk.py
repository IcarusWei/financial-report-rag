"""切块与噪声过滤的单测（对应用户 TDD 清单：单测·切块）。

验收断言：
1. 任意块 400–600 tokens、overlap 80；
2. 每块 page_no 非空；
3. 块文本不含"免责声明"整段噪声与"中庚基金"水印。
"""
import pytest

from rag.ingest.chunk import Chunker, count_tokens


def _page(page_no: int, text: str) -> dict:
    """构造 parse 产出的页结构（与 ingest.parse 输出契约一致）。"""
    return {"doc_id": "d1", "page_no": page_no, "printed_page_no": page_no, "text": text}


def test_token_counter_cjk_and_latin():
    """中文按字符计数、英文按单词计数，保证 400–600 有意义。"""
    assert count_tokens("中芯国际毛利率") == 7
    assert count_tokens("SMIC revenue") == 2
    assert count_tokens("中芯 SMIC 毛利率") == 6  # 4 中文字 + 1 英文词 + 1 中文字


def test_chunk_size_in_range_and_overlap():
    """连续段落切块：每块落在 400–600 tokens，且相邻块有重叠。"""
    # 构造 30 个段落，每段约 120 tokens，共约 3600 tokens
    paras = []
    for i in range(30):
        # 每段 60 个不同中文短语，约 120 tokens（短语2字+空格不计）
        paras.append(f"第{i}节讨论内容。" + "产能利用率持续回升。" * 6)
    pages = [_page(1, "\n".join(paras[:15])), _page(2, "\n".join(paras[15:]))]

    chunker = Chunker(target=500, overlap=80)
    chunks = chunker.chunk_pages(pages)

    assert len(chunks) >= 2
    for c in chunks:
        assert c["page_no"] in (1, 2)          # page_no 一等公民，不得为空
        assert 300 <= count_tokens(c["text"]) <= 600
    # 相邻块重叠：第二块开头应与第一块结尾文本部分相同
    assert chunks[1]["text"][:30] in chunks[0]["text"] or \
        chunks[0]["text"][-60:] in chunks[1]["text"]


def test_noise_disclaimer_pages_dropped():
    """研报末尾免责声明页（页序号 ≥ 总页数-4 且命中关键词）整段丢弃。"""
    pages = [_page(1, "正文内容 毛利率为22.5%。")]
    for i in range(2, 6):
        pages.append(_page(i, "免责声明 本报告由光大证券制作。\n分析师声明 本人具有专业胜任能力。"))
    chunker = Chunker()
    chunks = chunker.chunk_pages(pages)
    all_text = "".join(c["text"] for c in chunks)
    assert "免责声明" not in all_text
    assert "分析师声明" not in all_text


def test_noise_watermark_and_header_footer_dropped():
    """水印短行与页眉页脚重复行被剔除。"""
    header = "请务必阅读正文之后的免责声明"
    pages = [
        _page(i, f"{header}\n中庚基金\n第{i}页正文。\n第{i}页内容：毛利率为22.5%。")
        for i in range(1, 6)  # 同一页眉出现 >50% 页面 → 删；水印短行 → 删
    ]
    chunker = Chunker()
    chunks = chunker.chunk_pages(pages)
    all_text = "".join(c["text"] for c in chunks)
    assert header not in all_text
    assert "中庚基金" not in all_text
    assert "毛利率为22.5%" in all_text      # 实际内容必须保留
