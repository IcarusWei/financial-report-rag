"""三道闸门（技术 Spec 6 / TDD 4.4）——答案出给用户前的强制检查。

1. 闸门1 无引用即丢弃：citations 为空的 claim 直接删除，不做补救措辞；
2. 闸门2 引用回查：page_no 存在性校验 + quote 与该页文本模糊匹配 ≥0.9（rapidfuzz）；
   引用页不存在 → 标 unverified，不抛错；
3. 闸门3 数值校验：claim 中每个数字须能在命中页文本或 facts 中找到同值（容差 0.5%）；
   不过携更高约束重生成一次；仍失败改写为"未在语料中找到可核验出处"。

任一 claim 被标 unverified → 整答 verified="partial"（BDD：引用不可核验时降级）。
"""
import re

from rapidfuzz import fuzz

MATCH_THRESHOLD = 90        # fuzz.partial_ratio 百分制，0.9 → 90
NUMBER_TOLERANCE = 0.005    # 数值容差 0.5%
REFUSAL_SENTENCE = "未在语料中找到可核验出处"

_NUM_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+|\d+")
# 期间/年份标记（如 2025Q1、2024A、2025 年、Q1），取数前剥离
_PERIOD_TOKEN_RE = re.compile(r"20\d{2}\s*[QqAaEe年]\s*[1-4]?|[Qq]\s*[1-4]")


def extract_numbers(text: str) -> list:
    """从文本抽取数字（含小数、千分位、百分号），千分位去逗号。

    先剥离期间标记（2025Q1 / 2024A / Q1 等），避免年份与季度编号被误当数值。
    """
    cleaned = _PERIOD_TOKEN_RE.sub("", text or "")
    return [float(m.group(0).replace(",", "")) for m in _NUM_RE.finditer(cleaned)]


def number_hit(n: float, page_text: str, facts: list, tol: float = NUMBER_TOLERANCE) -> bool:
    """数值 n 是否能在页文本或 facts 表中找到同值（相对容差 tol）。

    - 页文本路径：抽取页文本中全部数字逐一比对；
    - facts 路径：与 facts.value 比对（排除该值来自其他口径的情况由上层处理）。
    """
    for m in page_text_numbers(page_text):
        if _close(n, m, tol):
            return True
    for f in facts:
        v = f.get("value")
        if v is not None and _close(n, float(v), tol):
            return True
    return False


def page_text_numbers(text: str) -> list:
    return extract_numbers(text or "")


def _close(a: float, b: float, tol: float) -> bool:
    denom = max(abs(b), 1e-9)
    return abs(a - b) / denom <= tol


def run_gates(claims: list, pages: dict, facts: list,
              regenerate=None) -> tuple:
    """按顺序执行三道闸门。

    参数：
    - claims: 生成器产出的 claim 列表 [{text, citations:[{doc_id, page_no, quote}]}]
    - pages:  {(doc_id, page_no): 页文本} 引用回查底册
    - facts:  facts 表行（数值校验第二来源）
    - regenerate: 闸门3 失败时的重生成函数 claim -> claim；None 则跳过重试

    返回 (claims, verified, confidence)。
    """
    verified = "full"
    kept = []

    for claim in claims:
        # ── 闸门1：无引用即丢弃 ──
        if not claim.get("citations"):
            verified = "partial"
            continue

        # ── 闸门2：引用回查 ──
        unverified = False
        for c in claim["citations"]:
            key = (c.get("doc_id"), c.get("page_no"))
            page_text = pages.get(key)
            if page_text is None:
                unverified = True            # 引用页不存在：标 unverified，不抛错
                continue
            score = fuzz.partial_ratio(c.get("quote", ""), page_text)
            if score < MATCH_THRESHOLD:
                unverified = True

        # ── 闸门3：数值校验 ──
        if not unverified:
            numbers = extract_numbers(claim.get("text", ""))
            cited_pages = [pages[(c["doc_id"], c["page_no"])]
                           for c in claim["citations"]
                           if (c.get("doc_id"), c.get("page_no")) in pages]
            joined = "\n".join(cited_pages)
            miss = [n for n in numbers if not number_hit(n, joined, facts)]
            if miss and regenerate is not None:
                retried = regenerate(claim)      # 携更高约束重生成一次
                miss2 = [n for n in extract_numbers(retried.get("text", ""))
                         if not number_hit(n, joined, facts)]
                if miss2:
                    claim = {**claim, "text": REFUSAL_SENTENCE}
                    unverified = True
            elif miss:
                claim = {**claim, "text": REFUSAL_SENTENCE}
                unverified = True

        if unverified:
            claim = {**claim, "unverified": True}
            verified = "partial"
        kept.append(claim)

    confidence = round(
        sum(0.0 if c.get("unverified") else 1.0 for c in kept) / max(len(kept), 1), 2)
    return kept, verified, confidence
