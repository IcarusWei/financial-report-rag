# -*- coding: utf-8 -*-
"""从提取文本中摘取关键数字的上下文原文（用于 curated facts 的 quote 校对）。"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

KEYWORDS = ["447", "578", "5682", "5,682", "22.47", "163.01", "13.56", "23.10",
            "1.09", "3.23", "资本开支", "89.6"]
FILES = [
    "【兴证国际】季度盈利低于预期，看好国产芯片长期空间.txt",
    "【国信证券】工业与汽车触底反弹，良率影响短期营收.txt",
    "【上海证券】中芯国际深度研究报告：晶圆制造龙头，领航国产芯片新征程.txt",
    "【中原证券】产能利用率显著提升，持续推进工艺迭代升级——中芯国际(688981)季报点评.txt",
    "中芯国际机构调研纪要.txt",
    "【东方证券】产能利用率提升，持续推进工艺迭代和产品性能升级.txt",
    "【华泰证券】中芯国际（688981）：上调港股目标价到63港币，看好DeepSeek推动代工需求强劲增长.txt",
]
for fname in FILES:
    path = Path(".work/text") / fname
    lines = path.read_text(encoding="utf-8").splitlines()
    page = 0
    print("=" * 20, fname[:22])
    for i, line in enumerate(lines):
        m = re.match(r"===== \[.*\] PDF第(\d+)页", line)
        if m:
            page = int(m.group(1))
            continue
        if any(k in line for k in KEYWORDS):
            print(f"p{page}|{line.strip()[:110]}")
