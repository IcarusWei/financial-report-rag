"""表格通道：对齐、抽单元格（技术 Spec 4.3 三步后处理）。

实测问题：page.find_tables() 存在列错位——光大损益表"主营收入"行抽出为
`6,322 | '' | 8,030`，2024 年数值落到错误列。三步修复：
① 丢全空列；② 表头年份取 x 中心、单元格按 x 中心就近归列；
③ 表首"（单位：百万美元）"提升为表级属性，整表继承。
抽不出时降级：返回空/低置信，不参与派生计算（守 R6）。
"""
import re

_UNIT_RE = re.compile(r"[（(]\s*单位[:：]\s*([^）)]{1,12})[）)]")
_YEAR_RE = re.compile(r"(20\d{2})\s*[EeAa]?$")


def detect_table_unit(rows: list) -> tuple:
    """步骤③：从表首若干行识别"（单位：X）"并提升为表级属性。

    返回 (unit | None, 去掉单位行后的 rows)。
    """
    unit = None
    kept = []
    for i, row in enumerate(rows):
        joined = "".join(str(c) if c is not None else "" for c in row)
        m = _UNIT_RE.search(joined)
        if m and unit is None and i <= 1:   # 只认表首两行内的单位声明
            unit = m.group(1).strip()
            continue                        # 单位行不再作为数据行保留
        kept.append(row)
    return unit, kept


def drop_empty_columns(rows: list) -> list:
    """步骤①：丢掉所有行均为空（''/None）的列。"""
    if not rows:
        return []
    n_cols = max(len(r) for r in rows)
    keep_cols = []
    for c in range(n_cols):
        if any(c < len(r) and r[c] not in (None, "") for r in rows):
            keep_cols.append(c)
    return [[r[c] if c < len(r) else None for c in keep_cols] for r in rows]


def align_table(rows: list, cell_x: dict, header_years: list) -> list:
    """步骤②：按单元格 x 中心就近归列，修复列错位。

    cell_x: {(row_idx, col_idx): x_center}；header_years: 表头年份列表。
    输出：[{"metric_cell": 名称, year: 值, ..., "value": 最新年份的值}]
    """
    # 找表头行（含年份的行）
    header_idx = None
    for i, row in enumerate(rows):
        joined = "".join(str(c) if c is not None else "" for c in row)
        if any(y in joined for y in header_years):
            header_idx = i
            break
    if header_idx is None:
        return []

    # 表头年份列的 x 中心
    year_x = {}
    for c, cell in enumerate(rows[header_idx]):
        if cell is None:
            continue
        m = _YEAR_RE.search(str(cell).strip())
        if m and (header_idx, c) in cell_x:
            year_x[m.group(1)] = cell_x[(header_idx, c)]

    out = []
    for i in range(header_idx + 1, len(rows)):
        row = rows[i]
        if not row or row[0] in (None, ""):
            continue
        item = {"metric_cell": str(row[0]).strip()}
        for c in range(1, len(row)):
            cell = row[c]
            if cell in (None, "") or (i, c) not in cell_x:
                continue
            x = cell_x[(i, c)]
            if not year_x:
                continue
            year = min(year_x, key=lambda y: abs(year_x[y] - x))  # 就近归列
            item[year] = str(cell).strip()
        # "value" 取最新年份的值（供槽位化直接使用）
        if item:
            years_in_item = [y for y in year_x if y in item]
            if years_in_item:
                item["value"] = item[max(years_in_item)]
                item["period"] = max(years_in_item) + "A"
        out.append(item)
    return out


def extract_table_rows(raw_rows: list, cell_x: dict = None) -> list:
    """表格抽取完整管线：单位提升 → 对齐/空列处理 → 行记录。

    cell_x 为 None 或无法对齐时降级：数据行含空单元格 → 返回 []（不参与计算）。
    """
    if not raw_rows:
        return []
    unit, rows = detect_table_unit(raw_rows)

    if cell_x:
        years = []
        for row in rows:
            for cell in row:
                if cell is None:
                    continue
                m = _YEAR_RE.search(str(cell).strip())
                if m:
                    years.append(m.group(1))
        years = sorted(set(years))
        if not years:
            return []
        aligned = align_table(rows, cell_x, years)
        for item in aligned:
            item["unit"] = unit
            item["confidence"] = 1.0
        return aligned

    # 无坐标信息：先丢空列，再检查是否可简单对齐
    rows = drop_empty_columns(rows)
    for row in rows[1:]:
        if any(c is None for c in row):
            return []                    # 抽不出 → 降级，不参与任何计算（R6）
    out = []
    for row in rows[1:]:
        out.append({"metric_cell": str(row[0]).strip(),
                    "value": str(row[-1]).strip() if len(row) > 1 else None,
                    "unit": unit, "confidence": 1.0})
    return out
