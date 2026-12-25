"""表格对齐单测（技术 Spec 4.3 三步后处理 / TDD 清单：单测·表格）。

背景：page.find_tables() 实测列错位——光大损益表"主营收入"行抽出为
`6,322 | '' | 8,030`，2024 年数值落到错误列。三步修复：
① 丢全空列；② 表头年份取 x 中心、单元格按 x 中心就近归列；
③ 表首"（单位：百万美元）"提升为表级属性。

TDD 清单验收断言：光大损益表 → 主营收入 2024 = 8030；单位 = 百万美元。
"""
from rag.ingest.table import align_table, drop_empty_columns, detect_table_unit


# 模拟 find_tables() 的列错位原始输出：
# 表头行 ["项目", "2023", "", "2024"]（x 坐标错位导致 2024 列拆出空列），
# "主营收入"行数值 8,030 落在错误的第 3 列。
RAW_ROWS = [
    ["项目", "2023", "", "2024"],
    ["主营收入", "6,322", "", "8,030"],
    ["毛利", "1,247", "", "1,872"],
]

# 单元格 x 中心坐标（模拟 PDF 版面）：主营收入行的 8,030 与表头"2024"的 x 中心最近
CELL_X = {
    (0, 0): 60, (0, 1): 300, (0, 2): 400, (0, 3): 500,
    (1, 0): 60, (1, 1): 300, (1, 2): 400, (1, 3): 500,
    (2, 0): 60, (2, 1): 300, (2, 2): 400, (2, 3): 500,
}


def test_step1_drop_empty_columns():
    """步骤①：全空列被丢弃。"""
    rows = drop_empty_columns(RAW_ROWS)
    assert all(len(r) == 3 for r in rows)          # ["项目","2023","2024"] 形状
    assert rows[0] == ["项目", "2023", "2024"]


def test_step2_align_by_x_center():
    """步骤②：按 x 中心对齐后，主营收入 2024 = 8030。"""
    rows = align_table(RAW_ROWS, cell_x=CELL_X, header_years=["2023", "2024"])
    rev = next(r for r in rows if r["metric_cell"] == "主营收入")
    assert rev["2024"] == "8,030" or rev["value"] == "8,030"


def test_step3_unit_promoted_to_table_attr():
    """步骤③：表首单位行提升为表级属性，逐单元格继承。"""
    rows_with_unit = [["（单位：百万美元）", "", ""], ["项目", "2023", "2024"],
                      ["主营收入", "6,322", "8,030"]]
    unit, rows = detect_table_unit(rows_with_unit)
    assert unit == "百万美元"
    assert all("（单位" not in cell for r in rows for cell in r)


def test_full_pipeline_guangdong_case():
    """完整管线：光大损益表（含表首单位行）→ 主营收入 2024=8030，单位=百万美元。"""
    from rag.ingest.table import extract_table_rows
    rows_with_unit = [["（单位：百万美元）", "", "", ""], *RAW_ROWS]
    result = extract_table_rows(rows_with_unit, cell_x=CELL_X)
    rev = next(r for r in result if r["metric_cell"] == "主营收入")
    assert rev["value"] == "8,030"
    assert rev["unit"] == "百万美元"


def test_unextractable_table_degrades_low_confidence():
    """抽不出（单元格 x 信息缺失且无法对齐）→ confidence=0.5，不参与计算（R6）。"""
    from rag.ingest.table import extract_table_rows
    result = extract_table_rows([["项目", "2024"], ["乱码列", None, None]],
                                cell_x=None)
    assert result == [] or all(r.get("confidence", 1.0) < 0.6 for r in result)
