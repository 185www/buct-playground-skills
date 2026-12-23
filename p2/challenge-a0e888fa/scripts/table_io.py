#!/usr/bin/env python3
"""Loss-aware table readers. Scientific cleaning rules live in cleaning.py."""
from __future__ import annotations

import csv
import json
import math
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any


class TableReadError(ValueError):
    pass


def decode_bytes(data: bytes) -> tuple[str, str, list[str]]:
    errors = []
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16"), "utf-16", errors
        except UnicodeError as exc:
            errors.append(f"utf-16: {exc}")
    try:
        return data.decode("utf-8-sig"), "utf-8-sig", errors
    except UnicodeError as exc:
        errors.append(f"utf-8-sig: {exc}")
    candidates: dict[str, str] = {}
    for encoding in ("cp1252", "gb18030"):
        try:
            text = data.decode(encoding)
            if "\x00" in text:
                raise UnicodeError("NUL byte in delimited text")
            candidates[encoding] = text
        except UnicodeError as exc:
            errors.append(f"{encoding}: {exc}")
    if not candidates:
        raise TableReadError("No supported reversible text decoding: " + " | ".join(errors))
    # GB18030 Chinese text normally contains consecutive high-byte pairs; cp1252
    # symbols such as micro sign and accented letters are usually isolated. Never
    # let a valid-but-mojibake GB18030 decoding silently win over that pattern.
    high_run = 0
    max_high_run = 0
    for byte in data:
        high_run = high_run + 1 if byte >= 128 else 0
        max_high_run = max(max_high_run, high_run)
    if max_high_run >= 2 and "gb18030" in candidates:
        selected = "gb18030"
    elif "cp1252" in candidates:
        selected = "cp1252"
    else:
        selected = "gb18030"
    errors.append(f"legacy_selection={selected}; max_consecutive_high_bytes={max_high_run}; declare encoding for ambiguous material")
    return candidates[selected], selected, errors


def _check_headers(headers: list[Any]) -> list[str]:
    result = [str(item) if item is not None else "" for item in headers]
    if not result or all(not item.strip() for item in result):
        raise TableReadError("Missing table header")
    if any(not item.strip() for item in result):
        raise TableReadError("Blank column name requires manual source repair")
    duplicates = sorted({item for item in result if result.count(item) > 1})
    if duplicates:
        raise TableReadError(f"Duplicate column names: {duplicates}")
    return result


def read_delimited(path: Path, delimiter: str | None = None, encoding: str | None = None) -> dict[str, Any]:
    data = path.read_bytes()
    if encoding:
        try:
            text = data.decode(encoding)
        except UnicodeError as exc:
            raise TableReadError(f"Declared {encoding} decoding failed: {exc}") from exc
        tried = []
        if "\x00" in text:
            raise TableReadError("NUL byte in delimited text")
    else:
        text, encoding, tried = decode_bytes(data)
    if delimiter is None:
        if path.suffix.lower() == ".tsv":
            delimiter = "\t"
        else:
            try:
                delimiter = csv.Sniffer().sniff(text[:16384], delimiters=",;\t|").delimiter
            except csv.Error:
                delimiter = ","
    reader = csv.reader(text.splitlines(keepends=True), delimiter=delimiter, strict=True)
    try:
        raw_rows = list(reader)
    except csv.Error as exc:
        raise TableReadError(f"Delimited parser failed near physical line {reader.line_num}: {exc}") from exc
    if not raw_rows:
        raise TableReadError("No header row")
    headers = _check_headers(raw_rows[0])
    rows, source_lines, warnings = [], [], []
    for index, values in enumerate(raw_rows[1:], start=1):
        if not values:
            warnings.append({"warning": "blank_physical_row_skipped", "source_row_index": index + 1})
            continue
        if len(values) != len(headers):
            raise TableReadError(f"Row {index + 1} has {len(values)} fields; expected {len(headers)}")
        rows.append(dict(zip(headers, values)))
        source_lines.append(index + 1)
    return {"headers": headers, "rows": rows, "source_lines": source_lines, "encoding": encoding,
            "delimiter": delimiter, "decode_attempts": tried, "warnings": warnings}


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON number is not supported: {value}")


def _json_loads(text: str) -> Any:
    # Keep the original decimal lexeme in Decimal; never create a binary float.
    return json.loads(text, parse_float=Decimal, parse_constant=_reject_json_constant)


def read_json_table(path: Path) -> dict[str, Any]:
    try:
        if path.suffix.lower() == ".jsonl":
            value = [_json_loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        else:
            value = _json_loads(path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise TableReadError(f"JSON table parsing failed: {exc}") from exc
    if isinstance(value, dict):
        for key in ("records", "rows", "data"):
            if isinstance(value.get(key), list):
                value = value[key]
                break
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise TableReadError("JSON table must be an array of objects or contain records/rows/data array")
    headers: list[str] = []
    for row in value:
        for key in row:
            if key not in headers:
                headers.append(str(key))
    if not headers and value:
        raise TableReadError("JSON records have no fields")
    rows = [{key: row.get(key) for key in headers} for row in value]
    return {"headers": headers, "rows": rows, "source_lines": list(range(1, len(rows) + 1)),
            "encoding": "utf-8-sig", "delimiter": None, "decode_attempts": [], "warnings": []}


def read_xlsx(path: Path) -> list[dict[str, Any]]:
    try:
        import openpyxl  # type: ignore
    except ImportError as exc:
        raise TableReadError("XLSX requires openpyxl; no unsupported silent conversion was attempted") from exc
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=False)
    except Exception as exc:
        raise TableReadError(f"XLSX parsing failed: {exc}") from exc
    tables = []
    try:
        for sheet in workbook.worksheets:
            values = [list(row) for row in sheet.iter_rows(values_only=True)]
            if not values:
                headers, rows = [], []
            else:
                headers = _check_headers(values[0])
                rows = []
                warnings = []
                decimalized_float_cells = 0
                for row_index, row in enumerate(values[1:], start=2):
                    padded = row[:len(headers)] + [None] * max(0, len(headers) - len(row))
                    if len(padded) != len(headers):
                        raise TableReadError(f"Sheet {sheet.title}: row width mismatch")
                    for column_index, value in enumerate(padded, start=1):
                        if isinstance(value, (datetime, date, time)):
                            padded[column_index - 1] = value.isoformat()
                            warnings.append({"warning": "xlsx_temporal_serialized_iso8601", "sheet": sheet.title,
                                             "row": row_index, "column": column_index, "original_type": type(value).__name__})
                        elif isinstance(value, float):
                            if not math.isfinite(value):
                                raise TableReadError(f"Sheet {sheet.title}: non-finite numeric cell at row {row_index}, column {column_index}")
                            # openpyxl exposes XLSX numbers as IEEE doubles. Use shortest
                            # round-trip decimal text so no Python binary float reaches Decimal
                            # arithmetic or JSON serialization; record the conversion in warnings.
                            padded[column_index - 1] = Decimal(str(value))
                            decimalized_float_cells += 1
                    rows.append(dict(zip(headers, padded)))
                if decimalized_float_cells:
                    warnings.append({"warning": "xlsx_numeric_float_cells_decimalized", "sheet": sheet.title,
                                     "cell_count": decimalized_float_cells,
                                     "note": "XLSX stores IEEE doubles; shortest round-trip decimal text is used before Decimal parsing"})
            if not values:
                warnings = []
            tables.append({"sheet": sheet.title, "headers": headers, "rows": rows,
                           "source_lines": list(range(2, len(rows) + 2)), "encoding": "xlsx",
                           "delimiter": None, "decode_attempts": [], "warnings": warnings})
    finally:
        workbook.close()
    return tables


def read_table(path: Path, options: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    options = options or {}
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        return read_xlsx(path)
    if suffix in (".json", ".jsonl"):
        return [read_json_table(path)]
    if suffix in (".csv", ".tsv", ".txt"):
        return [read_delimited(path, options.get("delimiter"), options.get("encoding"))]
    raise TableReadError(f"Unsupported table extension: {suffix}; use an explicit documented conversion")
