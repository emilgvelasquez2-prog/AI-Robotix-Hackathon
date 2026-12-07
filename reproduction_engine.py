"""Constrained, auditable calculations over supplied tabular data.

The planner describes an operation; this module alone chooses and runs the code.
Uploaded programs and arbitrary model-generated Python are never executed.
"""

from __future__ import annotations

import csv
import math
import statistics
from pathlib import Path
from typing import Any

from openpyxl import load_workbook


OPERATIONS = {"count", "sum", "mean", "median", "stdev", "min", "max", "proportion", "correlation", "group_count", "group_mean"}
MAX_ROWS = 250_000
MAX_FILTERS = 4


def table_schema(path: Path) -> dict[str, Any]:
    """Describe actual columns and row count without sending the full dataset to an AI."""
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream)
            header = next(reader, [])
            preview = [row[:12] for _, row in zip(range(3), reader)]
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = max(sum(1 for _ in csv.reader(stream)) - 1, 0)
        return {"path": path.name, "columns": header[:80], "rows": rows, "preview": preview}
    if path.suffix.lower() in {".xlsx", ".xls"}:
        if path.suffix.lower() == ".xls":
            import xlrd
            book = xlrd.open_workbook(path, on_demand=True)
            return {"path": path.name, "sheets": [{"name": s.name, "columns": [str(s.cell_value(0, c)) for c in range(min(s.ncols, 80))] if s.nrows else [], "rows": max(s.nrows - 1, 0)} for s in book.sheets()[:20]]}
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            return {"path": path.name, "sheets": [{"name": s.title, "columns": [str(v) if v is not None else "" for v in next(s.values, ())][:80], "rows": max(s.max_row - 1, 0)} for s in book.worksheets[:20]]}
        finally:
            book.close()
    raise ValueError("Unsupported table format")


def _rows(path: Path, sheet: str | None) -> tuple[list[str], list[dict[str, Any]]]:
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            header = reader.fieldnames or []
            if len(header) != len(set(header)) or not all(header):
                raise ValueError("Table needs unique, nonempty column names")
            rows = []
            for row in reader:
                if len(rows) >= MAX_ROWS:
                    raise ValueError(f"Table exceeds {MAX_ROWS} rows")
                rows.append(row)
            return header, rows
    if path.suffix.lower() == ".xlsx":
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            if sheet not in book.sheetnames:
                raise ValueError(f"Sheet missing: {sheet}")
            iterator = book[sheet].values
            header = [str(v) if v is not None else "" for v in next(iterator, ())]
            if len(header) != len(set(header)) or not all(header):
                raise ValueError("Table needs unique, nonempty column names")
            rows = []
            for values in iterator:
                if len(rows) >= MAX_ROWS:
                    raise ValueError(f"Table exceeds {MAX_ROWS} rows")
                rows.append(dict(zip(header, values)))
            return header, rows
        finally:
            book.close()
    if path.suffix.lower() == ".xls":
        import xlrd
        book = xlrd.open_workbook(path, on_demand=True)
        if sheet not in book.sheet_names():
            raise ValueError(f"Sheet missing: {sheet}")
        source = book.sheet_by_name(sheet)
        header = [str(source.cell_value(0, c)) for c in range(source.ncols)]
        if len(header) != len(set(header)) or not all(header):
            raise ValueError("Table needs unique, nonempty column names")
        if source.nrows - 1 > MAX_ROWS:
            raise ValueError(f"Table exceeds {MAX_ROWS} rows")
        return header, [dict(zip(header, source.row_values(r))) for r in range(1, source.nrows)]
    raise ValueError("Unsupported table format")


def _number(value: Any) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Nonfinite numeric value")
    return number


def execute_table_analysis(folder: Path, spec: dict[str, Any]) -> dict[str, Any]:
    from review_agent import safe_file, sha256

    operation = spec.get("operation")
    if operation not in OPERATIONS:
        raise ValueError(f"Unsupported table operation: {operation}")
    path = safe_file(folder, str(spec.get("path", "")))
    if path.suffix.lower() not in {".csv", ".xlsx", ".xls"}:
        raise ValueError("Only CSV and Excel tables are supported")
    if path.stat().st_size > 40 * 1024 * 1024:
        raise ValueError("Table exceeds 40 MB limit")
    sheet = spec.get("sheet")
    header, rows = _rows(path, sheet)
    column = spec.get("column")
    other = spec.get("other_column")
    filters = spec.get("filters", [])
    if not isinstance(filters, list) or len(filters) > MAX_FILTERS:
        raise ValueError("Invalid filters")
    used = [column, other] + [f.get("column") for f in filters if isinstance(f, dict)]
    if any(c not in header for c in used if c is not None):
        raise ValueError("A requested column is absent from the table")
    if any(not isinstance(f, dict) or f.get("operator") not in {"eq", "ne", "gt", "ge", "lt", "le"} for f in filters):
        raise ValueError("Unsupported filter")
    if operation in {"sum", "mean", "median", "stdev", "min", "max", "proportion", "correlation", "group_mean"} and column not in header:
        raise ValueError("Numeric column is required")
    if operation in {"correlation", "group_count", "group_mean"} and other not in header:
        raise ValueError("Other column is required")

    def matches(row: dict[str, Any]) -> bool:
        for rule in filters:
            left, right, op = row[rule["column"]], rule.get("value"), rule["operator"]
            if op in {"eq", "ne"}:
                ok = str(left).strip().casefold() == str(right).strip().casefold()
                if ok != (op == "eq"):
                    return False
            else:
                a, b = _number(left), _number(right)
                if not {"gt": a > b, "ge": a >= b, "lt": a < b, "le": a <= b}[op]:
                    return False
        return True

    selected = [row for row in rows if matches(row)]
    if not selected:
        raise ValueError("No rows match the filters")
    missing = {None, ""}
    if operation == "count":
        value = float(len(selected))
        used_rows = len(selected)
    elif operation == "group_count":
        target = str(spec.get("group_value", "")).strip().casefold()
        value = float(sum(str(row[other]).strip().casefold() == target for row in selected))
        used_rows = len(selected)
    elif operation == "proportion":
        target = str(spec.get("numerator_value", "")).strip().casefold()
        value = sum(str(row[column]).strip().casefold() == target for row in selected) / len(selected)
        if spec.get("scale") == "percent": value *= 100
        used_rows = len(selected)
    else:
        if operation == "group_mean":
            target = str(spec.get("group_value", "")).strip().casefold()
            selected = [row for row in selected if str(row[other]).strip().casefold() == target]
        numeric = [_number(row[column]) for row in selected if row[column] not in missing]
        used_rows = len(numeric)
        if not numeric:
            raise ValueError("No numeric values found")
        if operation == "sum": value = math.fsum(numeric)
        elif operation in {"mean", "group_mean"}: value = statistics.fmean(numeric)
        elif operation == "median": value = statistics.median(numeric)
        elif operation == "stdev": value = statistics.stdev(numeric)
        elif operation == "min": value = min(numeric)
        elif operation == "max": value = max(numeric)
        elif operation == "correlation":
            pairs = [(_number(row[column]), _number(row[other])) for row in selected if row[column] not in missing and row[other] not in missing]
            if len(pairs) < 3: raise ValueError("Correlation requires at least three pairs")
            xs, ys = zip(*pairs)
            value = statistics.correlation(xs, ys)
            used_rows = len(pairs)
        else: raise ValueError("Unsupported table operation")
    if not math.isfinite(value):
        raise ValueError("Calculation produced a nonfinite result")
    return {"value": value, "rows_total": len(rows), "rows_selected": len(selected), "rows_used": used_rows,
            "source": path.relative_to(folder).as_posix(), "sha256": sha256(path), "sheet": sheet,
            "operation": operation, "column": column, "other_column": other, "filters": filters,
            "group_value": spec.get("group_value"), "numerator_value": spec.get("numerator_value"), "scale": spec.get("scale")}
