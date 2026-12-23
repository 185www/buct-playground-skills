#!/usr/bin/env python3
"""Data discovery, audit, statistics, and result-contract helpers for sciviz.

No dataset names or column names are hard-coded. All returned statistics are
computed from the loaded source rows; missing values are handled per figure.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd

ROW_ID = "__source_row__"
SOURCE_ID = "__source_id__"
INTERNAL_COLUMNS = {ROW_ID, SOURCE_ID}
TABLE_EXTENSIONS = {".csv", ".tsv", ".txt", ".json", ".jsonl", ".ndjson", ".xlsx", ".xls"}
SQLITE_EXTENSIONS = {".sqlite", ".sqlite3", ".db"}


class DataError(ValueError):
    """An input or specification error that must be visible in result.json."""


def json_safe(value: Any) -> Any:
    if value is None or value is pd.NA:
        return None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, np.ndarray):
        return [json_safe(item) for item in value.tolist()]
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item) for item in value]
    if pd.isna(value):
        return None
    return value


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # json_safe removes accidental nonfinite values; allow_nan=False makes the
    # strict-JSON guarantee fail closed rather than emitting Infinity/NaN.
    path.write_text(json.dumps(json_safe(payload), ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def read_json(path: Path) -> Any:
    def reject_constant(token: str) -> None:
        raise DataError(f"Non-standard JSON numeric constant {token} in {path}")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def dataframe_hash(frame: pd.DataFrame) -> str:
    safe = frame.copy()
    for column in safe.columns:
        if pd.api.types.is_datetime64_any_dtype(safe[column]):
            safe[column] = safe[column].dt.strftime("%Y-%m-%dT%H:%M:%S.%f%z")
    payload = safe.to_csv(index=False, lineterminator="\n", date_format="%Y-%m-%dT%H:%M:%S.%f").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def stable_seed(text: str, base: int = 20261214) -> int:
    value = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16)
    return (base + value) % (2**32)


def quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


@dataclass
class TableData:
    table_id: str
    frame: pd.DataFrame
    source_path: Path
    query: str | None = None
    sheet: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def data_columns(self) -> list[str]:
        return [column for column in self.frame.columns if column not in INTERNAL_COLUMNS]


def _add_row_ids(frame: pd.DataFrame, table_id: str) -> pd.DataFrame:
    result = frame.copy()
    result.columns = [str(column) for column in result.columns]
    result.insert(0, ROW_ID, np.arange(1, len(result) + 1, dtype=int))
    result.insert(0, SOURCE_ID, table_id)
    return result


def _read_delimited(path: Path, notes: list[str]) -> pd.DataFrame:
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            if path.suffix.lower() in {".txt", ".tsv"}:
                separator = "\t" if path.suffix.lower() == ".tsv" else None
                frame = pd.read_csv(path, encoding=encoding, sep=separator, engine="python" if separator is None else "c")
            else:
                frame = pd.read_csv(path, encoding=encoding, low_memory=False)
            if encoding != "utf-8-sig":
                notes.append(f"Decoded {path.name} as {encoding}; UTF-8 decoding failed.")
            return frame
        except UnicodeDecodeError as exc:
            last_error = exc
    raise DataError(f"Could not decode delimited file {path}: {last_error}")


def _read_json_table(path: Path) -> pd.DataFrame:
    if path.suffix.lower() in {".jsonl", ".ndjson"}:
        return pd.read_json(path, lines=True)
    payload = read_json(path)
    if isinstance(payload, list):
        return pd.DataFrame(payload)
    if isinstance(payload, dict):
        for key in ("records", "rows", "data", "observations", "values"):
            if isinstance(payload.get(key), list):
                return pd.DataFrame(payload[key])
        return pd.DataFrame([payload])
    raise DataError(f"JSON table {path} is neither records nor an object containing records.")


def extract_sql_queries(case: dict[str, Any]) -> list[dict[str, str]]:
    queries: list[dict[str, str]] = []

    def visit(node: Any, trail: str = "case") -> None:
        if isinstance(node, dict):
            sql_value = node.get("sql")
            if isinstance(sql_value, str) and re.match(r"^\s*(select|with)\b", sql_value, re.I):
                identifier = str(node.get("id") or node.get("name") or f"query_{len(queries) + 1}")
                database = str(node.get("database") or node.get("source") or "")
                queries.append({"id": identifier, "sql": sql_value, "database": database, "path": trail})
            for key, value in node.items():
                if key != "sql":
                    visit(value, f"{trail}.{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                visit(value, f"{trail}[{index}]")

    visit(case)
    return queries


def discover_tables(input_dir: Path, case: dict[str, Any], max_sources: int = 32) -> tuple[dict[str, TableData], list[dict[str, Any]]]:
    if not input_dir.is_dir():
        raise DataError(f"Input directory does not exist: {input_dir}")
    paths = sorted(path for path in input_dir.rglob("*") if path.is_file() and not path.name.startswith("."))
    tables: dict[str, TableData] = {}
    sources: list[dict[str, Any]] = []
    queries = extract_sql_queries(case)
    for path in paths:
        if path.name in {"case.json", "task.md"} or path.suffix.lower() not in TABLE_EXTENSIONS | SQLITE_EXTENSIONS:
            continue
        if len(tables) >= max_sources:
            sources.append({"path": str(path), "status": "skipped", "reason": f"source limit {max_sources} reached"})
            continue
        suffix = path.suffix.lower()
        source_record: dict[str, Any] = {"path": str(path), "sha256": sha256_file(path), "status": "loaded", "tables": []}
        notes: list[str] = []
        try:
            if suffix in TABLE_EXTENSIONS:
                if suffix in {".xlsx", ".xls"}:
                    if suffix == ".xlsx":
                        try:
                            import openpyxl  # noqa: F401
                        except ImportError as exc:
                            raise DataError(f"Reading .xlsx input {path.name} requires openpyxl; the file was not treated as empty.") from exc
                        excel_engine = "openpyxl"
                    else:
                        try:
                            import xlrd  # noqa: F401
                        except ImportError as exc:
                            raise DataError(f"Reading legacy .xls input {path.name} requires xlrd; install xlrd and rerun. The file was not treated as empty.") from exc
                        excel_engine = "xlrd"
                    sheets = pd.read_excel(path, sheet_name=None, engine=excel_engine)
                    for sheet_name, frame in sheets.items():
                        table_id = f"{path.stem}::{sheet_name}"
                        tables[table_id] = TableData(table_id, _add_row_ids(frame, table_id), path, sheet=str(sheet_name), notes=notes)
                        source_record["tables"].append(table_id)
                else:
                    frame = _read_json_table(path) if suffix in {".json", ".jsonl", ".ndjson"} else _read_delimited(path, notes)
                    table_id = path.stem
                    suffix_number = 2
                    while table_id in tables:
                        table_id = f"{path.stem}_{suffix_number}"
                        suffix_number += 1
                    tables[table_id] = TableData(table_id, _add_row_ids(frame, table_id), path, notes=notes)
                    source_record["tables"].append(table_id)
            else:
                connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
                try:
                    names = pd.read_sql_query(
                        "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') "
                        "AND name NOT LIKE 'sqlite_%' ORDER BY name", connection
                    )
                    matched_queries = [query for query in queries if not query["database"] or query["database"] in {path.name, path.stem, str(path)}]
                    if matched_queries:
                        for query in matched_queries:
                            table_id = f"{path.stem}::{query['id']}"
                            frame = pd.read_sql_query(query["sql"], connection)
                            tables[table_id] = TableData(table_id, _add_row_ids(frame, table_id), path, query=query["sql"], notes=notes)
                            source_record["tables"].append(table_id)
                    else:
                        for row in names.itertuples(index=False):
                            table_id = f"{path.stem}::{row.name}"
                            query = f"SELECT * FROM {quote_identifier(str(row.name))}"
                            frame = pd.read_sql_query(query, connection)
                            tables[table_id] = TableData(table_id, _add_row_ids(frame, table_id), path, query=query, notes=notes)
                            source_record["tables"].append(table_id)
                finally:
                    connection.close()
            source_record["notes"] = notes
        except Exception as exc:
            source_record["status"] = "failed"
            source_record["error"] = f"{type(exc).__name__}: {exc}"
        sources.append(source_record)
    return tables, sources


def infer_clean_frame(table: TableData) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    frame = table.frame.copy()
    changes: list[dict[str, Any]] = []
    for column in table.data_columns:
        series = frame[column]
        if pd.api.types.is_numeric_dtype(series) or pd.api.types.is_datetime64_any_dtype(series):
            continue
        nonmissing = series.dropna()
        if nonmissing.empty:
            continue
        as_text = nonmissing.astype(str).str.strip()
        numeric = pd.to_numeric(as_text.str.replace(",", "", regex=False), errors="coerce")
        if numeric.notna().all():
            frame[column] = pd.to_numeric(series.astype("string").str.strip().str.replace(",", "", regex=False), errors="coerce")
            changes.append({"table": table.table_id, "column": column, "action": "numeric_parse", "affected_rows": int(nonmissing.size), "reason": "Every non-missing value was numeric after trimming and thousands-separator removal."})
            continue
        if re.search(r"(^|[_\s])(date|time|datetime)($|[_\s])|日期|时间", column, re.I):
            parsed = pd.to_datetime(series, errors="coerce", format="mixed")
            if parsed.notna().sum() / max(1, nonmissing.size) >= 0.8:
                frame[column] = parsed
                changes.append({"table": table.table_id, "column": column, "action": "datetime_parse", "affected_rows": int(parsed.notna().sum()), "unparsed_nonmissing_rows": int(nonmissing.size - parsed.notna().sum()), "reason": "Column name and at least 80% parseable values supported datetime conversion."})
    return frame, changes


def extract_units(case: dict[str, Any]) -> dict[str, str]:
    units: dict[str, str] = {}

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            for key in ("units", "unit_by_column", "column_units"):
                mapping = node.get(key)
                if isinstance(mapping, dict):
                    for column, unit in mapping.items():
                        if isinstance(unit, (str, int, float)) and str(unit).strip():
                            units[str(column)] = str(unit).strip()
            name = node.get("column", node.get("field", node.get("name")))
            unit = node.get("unit")
            if name is not None and isinstance(unit, (str, int, float)) and str(unit).strip():
                units[str(name)] = str(unit).strip()
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(case)
    return units


def column_unit(column: str, units: dict[str, str], overrides: dict[str, str] | None = None) -> str | None:
    if overrides and column in overrides and str(overrides[column]).strip():
        return str(overrides[column]).strip()
    if column in units:
        return units[column]
    match = re.search(r"[\(\[]\s*([^\)\]]{1,30}?)\s*[\)\]]\s*$", column)
    if match and not re.search(r"unit not reported|单位未", match.group(1), re.I):
        return match.group(1).strip()
    return None


def axis_label(column: str, units: dict[str, str], overrides: dict[str, str] | None = None, computed: str | None = None) -> str:
    if computed:
        return computed
    unit = column_unit(column, units, overrides)
    if unit is None:
        return f"{column} (unit not reported)"
    terminal_unit = re.search(r"[\(\[]\s*([^\)\]]{1,60}?)\s*[\)\]]\s*$", column)
    if terminal_unit:
        reported_parts = [part.strip() for part in re.split(r"[,;]", terminal_unit.group(1))]
        if unit in reported_parts or re.search(r"[\(\[]\s*" + re.escape(unit) + r"\s*[\)\]]\s*$", column):
            return column.strip()
    return f"{column} ({unit})"


def profile_table(table: TableData, cleaned: pd.DataFrame, units: dict[str, str]) -> dict[str, Any]:
    raw_columns = table.data_columns
    duplicate_mask = table.frame[raw_columns].duplicated(keep=False) if raw_columns else pd.Series(False, index=table.frame.index)
    duplicate_extra = int(table.frame[raw_columns].duplicated(keep="first").sum()) if raw_columns else 0
    columns: list[dict[str, Any]] = []
    for column in raw_columns:
        raw = table.frame[column]
        series = cleaned[column]
        nonmissing = series.dropna()
        if pd.api.types.is_datetime64_any_dtype(series):
            inferred = "datetime"
        elif pd.api.types.is_bool_dtype(series) or pd.api.types.is_categorical_dtype(series):
            inferred = "categorical"
        elif pd.api.types.is_numeric_dtype(series):
            inferred = "numeric"
        else:
            inferred = "categorical" if nonmissing.nunique() <= max(20, int(0.5 * max(1, len(nonmissing)))) else "text"
        record: dict[str, Any] = {
            "name": column,
            "source_dtype": str(raw.dtype),
            "analysis_dtype": str(series.dtype),
            "inferred_type": inferred,
            "unit": column_unit(column, units),
            "missing": int(series.isna().sum()),
            "nonmissing": int(series.notna().sum()),
            "unique_nonmissing": int(nonmissing.nunique()),
            "examples": [json_safe(value) for value in nonmissing.iloc[:3].tolist()],
        }
        if inferred == "numeric":
            numeric = pd.to_numeric(series, errors="coerce")
            numeric_values = numeric.to_numpy(dtype=float, na_value=np.nan)
            finite_mask = pd.Series(series.notna().to_numpy() & np.isfinite(numeric_values), index=series.index)
            nonfinite_mask = series.notna() & ~finite_mask
            finite = numeric.loc[finite_mask].astype(float)
            record.update({
                "finite": int(finite_mask.sum()),
                "nonfinite": int(nonfinite_mask.sum()),
                "unique_finite": int(finite.nunique()),
                "examples": [json_safe(value) for value in finite.iloc[:3].tolist()],
            })
            if not finite.empty:
                q1, q3 = finite.quantile([0.25, 0.75])
                iqr = q3 - q1
                lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
                record.update({
                    "min": json_safe(finite.min()), "median": json_safe(finite.median()), "max": json_safe(finite.max()),
                    "iqr_outliers_retained": int(((finite < lower) | (finite > upper)).sum()),
                    "iqr_fence": [json_safe(lower), json_safe(upper)],
                    "nonpositive": int((finite <= 0).sum()),
                })
            else:
                record.update({"min": None, "median": None, "max": None, "iqr_outliers_retained": 0, "iqr_fence": [None, None], "nonpositive": 0})
        columns.append(record)
    return {
        "table_id": table.table_id,
        "source_path": str(table.source_path),
        "query": table.query,
        "rows": int(len(table.frame)),
        "columns": columns,
        "exact_duplicate_rows_in_any_group": int(duplicate_mask.sum()),
        "exact_duplicate_rows_beyond_first": duplicate_extra,
        "duplicate_policy": "retain",
        "raw_sha256": dataframe_hash(table.frame),
        "cleaned_sha256": dataframe_hash(cleaned),
        "notes": table.notes,
    }


def _column_aliases(column: str) -> list[str]:
    aliases = [str(column)]
    unit_stripped = re.sub(r"\s*[\(\[][^\)\]]+[\)\]]\s*$", "", str(column)).strip()
    if unit_stripped and unit_stripped != str(column):
        aliases.append(unit_stripped)
    return aliases


def mentioned_columns(task_text: str, columns: Iterable[str]) -> list[str]:
    """Return columns explicitly named in task text, in textual mention order.

    Short ASCII identifiers require token boundaries: a column named ``x`` must
    not be considered mentioned merely because the letter occurs in another word.
    A unit suffix in parentheses/brackets may be omitted in the task wording.
    """
    mentions: list[tuple[int, str]] = []
    for column in columns:
        aliases = _column_aliases(column)
        positions: list[int] = []
        for alias in aliases:
            if re.search(r"[A-Za-z0-9_]", alias) and alias.replace("_", "").isalnum():
                match = re.search(r"(?<![A-Za-z0-9_])" + re.escape(alias) + r"(?![A-Za-z0-9_])", task_text, re.I)
            else:
                match = re.search(re.escape(alias), task_text, re.I)
            if match:
                positions.append(match.start())
        if positions:
            mentions.append((min(positions), str(column)))
    return [column for _, column in sorted(mentions, key=lambda item: item[0])]


def statistical_semantics(case: dict[str, Any]) -> dict[str, Any]:
    """Extract declared statistical semantics without inferring independence.

    Only actual case values are consulted; output-contract descriptors are not
    evidence. Conflicting declarations fail closed and are reported.
    """
    names = {
        "design": {"design", "statistical_design", "analysis_design", "inference_design", "sampling_design"},
        "paired": {"paired"},
        "pair_id": {"pair_id", "pair_identifier", "matched_id"},
        "subject_id": {"subject_id", "participant_id"},
        "observation_unit": {"observation_unit", "sampling_unit", "independent_unit", "experimental_unit"},
        "repeat_structure": {"repeat_structure", "replicate_structure", "repeated_structure", "repeated_measures", "independent_replicates"},
        "replicate_id": {"replicate_id", "replicate_identifier"},
    }
    found: dict[str, list[Any]] = {key: [] for key in names}

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "output_contract":
                    continue
                normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
                for target, candidates in names.items():
                    if normalized in {re.sub(r"[^a-z0-9]", "", item) for item in candidates} and isinstance(value, (str, bool, int, float, dict)):
                        found[target].append(value)
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(case)
    issues: list[str] = []

    def distinct(target: str) -> list[Any]:
        values = []
        for value in found[target]:
            marker = json.dumps(json_safe(value), sort_keys=True, ensure_ascii=False)
            if marker not in {json.dumps(json_safe(item), sort_keys=True, ensure_ascii=False) for item in values}:
                values.append(value)
        return values

    design_values: list[str] = []
    for value in distinct("design"):
        if not isinstance(value, str):
            continue
        normalized = value.lower()
        if re.search(r"paired|within[- ](?:subject|participant)s?|repeated[- ]measures|matched|配对|受试者内|重复测量", normalized):
            design_values.append("paired")
        if re.search(r"independent|between[- ](?:subject|participant)s?|unpaired|独立|非配对|受试者间", normalized):
            design_values.append("independent")
    paired_values = distinct("paired")
    if any(value is True for value in paired_values):
        design_values.append("paired")
    design_values = sorted(set(design_values))
    design = design_values[0] if len(design_values) == 1 else None
    if len(design_values) > 1:
        issues.append("Conflicting paired/independent design declarations.")

    def unique_scalar(target: str) -> Any:
        values = distinct(target)
        if len(values) > 1:
            issues.append(f"Conflicting {target} declarations: {values!r}.")
            return None
        return values[0] if values else None

    pair_values = distinct("pair_id")
    if design == "paired" and not pair_values:
        pair_values = distinct("subject_id")
    if len(pair_values) > 1:
        issues.append(f"Conflicting pair_id declarations: {pair_values!r}.")
    pair_id = pair_values[0] if len(pair_values) == 1 and isinstance(pair_values[0], str) else None
    observation_unit = unique_scalar("observation_unit")
    if not isinstance(observation_unit, str) or not observation_unit.strip():
        if observation_unit is not None:
            issues.append("observation_unit must be a non-empty string.")
        observation_unit = None
    repeat_values = distinct("repeat_structure")
    replicate_values = distinct("replicate_id")
    if len(repeat_values) > 1:
        issues.append(f"Conflicting repeat_structure declarations: {repeat_values!r}.")
    repeat_structure: Any = repeat_values[0] if len(repeat_values) == 1 else None
    if repeat_structure is None and len(replicate_values) == 1:
        repeat_structure = {"replicate_id": replicate_values[0]}
    if design is None and not design_values and found["design"]:
        issues.append("Design declaration does not unambiguously establish independent or paired inference.")
    return {
        "design": design,
        "pair_id": pair_id,
        "observation_unit": observation_unit,
        "repeat_structure": repeat_structure,
        "issues": issues,
    }


INTENT_PATTERNS = {
    "correlation": re.compile(r"correlat|scatter|\b(?:spearman|pearson)\b|相关|散点|秩相关", re.I),
    "time": re.compile(r"time[- ]series|\btrend\b|over time|against time|随时间|时间序列|趋势", re.I),
    "distribution": re.compile(r"distribution|histogram|\becdf\b|分布|直方图", re.I),
    "composition": re.compile(r"composition|proportion|frequency|count by|构成|占比|频数", re.I),
    "comparison": re.compile(r"compar|group(?:ed)? by|across groups|between groups|比较|分组|组间", re.I),
}


def _intent_negated(text: str, start: int) -> bool:
    prefix = text[max(0, start - 45):start]
    return bool(re.search(r"(?:do\s+not|don't|without|\bno\b|不要|不得|无需|不进行)[^.!?\n]*$", prefix, re.I))


def _detect_intents(text: str) -> list[tuple[int, str]]:
    matches: list[tuple[int, str]] = []
    for kind, pattern in INTENT_PATTERNS.items():
        match = pattern.search(text)
        if match and not _intent_negated(text, match.start()):
            matches.append((match.start(), kind))
    kinds = {kind for _, kind in matches}
    if "distribution" in kinds and "comparison" in kinds and not re.search(r"mean|average|raw observations?|confidence interval|\bCI\b|均值|平均|原始点|置信区间", text, re.I):
        matches = [item for item in matches if item[1] != "comparison"]
    return [item for item in sorted(matches) if not (item[1] == "comparison" and "distribution" in kinds and "comparison" not in {k for _, k in matches})]


def intent_clauses(task_text: str) -> list[str]:
    """Split explicit multi-figure clauses without splitting 'x and y'."""
    primary = [part.strip(" \t-*") for part in re.split(r"(?:\r?\n+|[;。；]|\.\s+|\?|！|？)\s*", task_text) if part.strip(" \t-*")]
    clauses: list[str] = []

    def split_segment(segment: str) -> None:
        conjunction = re.compile(
            r"(?:\s+and\s+|\s+then\s+|，\s*并\s*|以及\s*|同时\s*|\+\s*)"
            r"(?=(?:a\s+|an\s+|the\s+|show\s+|plot\s+|create\s+|draw\s+|compare\s+|比较\s*|绘制\s*)?"
            r"(?:scatter|histogram|distribution|time[- ]series|trend|composition|frequency|compar|散点|直方图|分布|时间|趋势|构成|频数|比较))",
            re.I,
        )
        for match in conjunction.finditer(segment):
            left, right = segment[:match.start()].strip(), segment[match.end():].strip()
            if left and right and _detect_intents(left) and _detect_intents(right):
                split_segment(left)
                split_segment(right)
                return
        clauses.append(segment.strip())

    for segment in primary or ([task_text.strip()] if task_text.strip() else []):
        split_segment(segment)
    return clauses


def requested_correlation_statistic(task_text: str) -> str:
    """Resolve Spearman before the generic 'correlation coefficient' phrase."""
    if re.search(r"spearman|rank[- ](?:order[- ])?correlation|斯皮尔曼|秩相关", task_text, re.I):
        return "spearman"
    if re.search(r"pearson|correlation coefficient|相关系数|皮尔逊", task_text, re.I):
        return "pearson"
    return "none"


def _table_columns(frame: pd.DataFrame) -> tuple[list[str], list[str], list[str], list[str]]:
    columns = [column for column in frame.columns if column not in INTERNAL_COLUMNS]
    numeric = [column for column in columns if pd.api.types.is_numeric_dtype(frame[column])]
    temporal = [column for column in columns if pd.api.types.is_datetime64_any_dtype(frame[column])]
    if not temporal:
        temporal = [column for column in numeric if re.search(r"(^|[_\s])(time|day|year|date)($|[_\s])|时间|日期", column, re.I)]
    categorical = [column for column in columns if column not in numeric + temporal and frame[column].nunique(dropna=True) <= 30]
    return columns, numeric, temporal, categorical


def _one(values: list[str], role: str, reasons: list[str], required: bool = True) -> str | None:
    values = list(dict.fromkeys(value for value in values if value is not None))
    if len(values) == 1:
        return values[0]
    if len(values) > 1:
        reasons.append(f"Ambiguous {role}: candidates={values}.")
    elif required:
        reasons.append(f"Missing explicitly resolvable {role}.")
    return None


def resolve_requirement(kind: str, evidence: str, cleaned: dict[str, pd.DataFrame], context_text: str | None = None) -> dict[str, Any]:
    """Resolve one independently identified task requirement across all tables."""
    candidates: list[dict[str, Any]] = []
    for table_id, frame in cleaned.items():
        if frame.empty:
            continue
        columns, numeric, temporal, categorical = _table_columns(frame)
        mentioned = mentioned_columns(evidence, columns)
        # Cardinality limits automatic grouping, not an explicitly named column;
        # the renderer remains responsible for refusing an overplotted figure.
        categorical = categorical + [column for column in mentioned if column not in numeric + temporal and column not in categorical]
        candidates.append({"table_id": table_id, "frame": frame, "columns": columns, "numeric": numeric, "temporal": temporal, "categorical": categorical, "mentioned": mentioned})
    if not candidates:
        return {"status": "unresolved", "unresolved_reasons": ["No non-empty table supports this requirement."]}
    mention_counts = [len(item["mentioned"]) for item in candidates]
    if max(mention_counts, default=0) > 0:
        candidates = [item for item, count in zip(candidates, mention_counts) if count == max(mention_counts)]
    table_hints = [item["table_id"] for item in candidates if re.search(re.escape(item["table_id"]), evidence, re.I) or re.search(re.escape(item["table_id"].split("::")[0]), evidence, re.I)]
    if len(set(table_hints)) == 1:
        candidates = [item for item in candidates if item["table_id"] == table_hints[0]]

    resolutions: list[dict[str, Any]] = []
    failures: list[str] = []
    for item in candidates:
        reasons: list[str] = []
        numeric, temporal, categorical = item["numeric"], item["temporal"], item["categorical"]
        mentioned_numeric = [column for column in item["mentioned"] if column in numeric]
        mentioned_temporal = [column for column in item["mentioned"] if column in temporal]
        mentioned_categorical = [column for column in item["mentioned"] if column in categorical]
        mapping: dict[str, Any] = {}
        if kind == "correlation":
            variables = mentioned_numeric
            if len(variables) != 2:
                _one(variables, "x/y variable pair (name exactly two numeric columns)", reasons)
            else:
                directional = None
                for y in variables:
                    for x in variables:
                        if x == y:
                            continue
                        y_names = "(?:" + "|".join(re.escape(alias) for alias in _column_aliases(y)) + ")"
                        x_names = "(?:" + "|".join(re.escape(alias) for alias in _column_aliases(x)) + ")"
                        pattern = y_names + r"\s+(?:versus|vs\.?|against|as a function of)\s+" + x_names
                        if re.search(pattern, evidence, re.I):
                            directional = (x, y)
                if directional:
                    mapping = {"x": directional[0], "y": directional[1]}
                else:
                    # Correlation is symmetric; textual mention order determines
                    # display orientation only, not a numerical fallback.
                    mapping = {"x": variables[0], "y": variables[1]}
                optional_categorical = mentioned_categorical or mentioned_columns(context_text or evidence, categorical)
                if len(optional_categorical) > 1:
                    reasons.append(f"Ambiguous optional color/group mapping: {optional_categorical}.")
                elif optional_categorical:
                    mapping["group"] = optional_categorical[0]
        elif kind == "distribution":
            value = _one(mentioned_numeric, "distribution value", reasons, required=bool(mentioned_numeric))
            if not mentioned_numeric and len(numeric) == 1:
                value = numeric[0]
            elif not mentioned_numeric and len(numeric) != 1:
                reasons.append(f"Distribution value is not named and the table has {len(numeric)} numeric candidates.")
            mapping = {"value": value}
            if len(mentioned_categorical) > 1:
                reasons.append(f"Ambiguous distribution group: {mentioned_categorical}.")
            elif mentioned_categorical:
                mapping["group"] = mentioned_categorical[0]
        elif kind == "comparison":
            value = _one(mentioned_numeric, "comparison value", reasons, required=bool(mentioned_numeric))
            if not mentioned_numeric and len(numeric) == 1:
                value = numeric[0]
            elif not mentioned_numeric and len(numeric) != 1:
                reasons.append(f"Comparison value is not named and the table has {len(numeric)} numeric candidates.")
            group = _one(mentioned_categorical, "comparison group", reasons, required=bool(mentioned_categorical))
            if not mentioned_categorical and len(categorical) == 1:
                group = categorical[0]
            elif not mentioned_categorical and len(categorical) != 1:
                reasons.append(f"Comparison group is not named and the table has {len(categorical)} categorical candidates.")
            mapping = {"group": group, "value": value}
        elif kind == "time":
            time_column = _one(mentioned_temporal, "time column", reasons, required=bool(mentioned_temporal))
            if not mentioned_temporal and len(temporal) == 1:
                time_column = temporal[0]
            elif not mentioned_temporal and len(temporal) != 1:
                reasons.append(f"Time column is not named and the table has {len(temporal)} temporal candidates.")
            value_candidates = [column for column in mentioned_numeric if column != time_column]
            value = _one(value_candidates, "time-series value", reasons, required=bool(value_candidates))
            remaining = [column for column in numeric if column != time_column]
            if not value_candidates and len(remaining) == 1:
                value = remaining[0]
            elif not value_candidates and len(remaining) != 1:
                reasons.append(f"Time-series value is not named and has {len(remaining)} candidates.")
            mapping = {"time": time_column, "value": value}
            if len(mentioned_categorical) > 1:
                reasons.append(f"Ambiguous time-series group: {mentioned_categorical}.")
            elif mentioned_categorical:
                mapping["group"] = mentioned_categorical[0]
        elif kind == "composition":
            category = _one(mentioned_categorical, "composition category", reasons, required=bool(mentioned_categorical))
            if not mentioned_categorical and len(categorical) == 1:
                category = categorical[0]
            elif not mentioned_categorical and len(categorical) != 1:
                reasons.append(f"Composition category is not named and has {len(categorical)} candidates.")
            mapping = {"category": category}
        else:
            reasons.append(f"Unsupported or unclear figure intent {kind!r}.")
        if reasons or any(value is None for value in mapping.values()):
            failures.append(f"{item['table_id']}: " + " ".join(reasons))
        else:
            resolutions.append({"status": "resolved", "source": item["table_id"], "variables": mapping, "unresolved_reasons": []})
    if len(resolutions) == 1:
        return resolutions[0]
    if len(resolutions) > 1:
        return {"status": "unresolved", "unresolved_reasons": ["Multiple input tables satisfy the requirement without a unique source mapping: " + ", ".join(item["source"] for item in resolutions)]}
    return {"status": "unresolved", "unresolved_reasons": failures or ["No unique variable/source mapping could be resolved."]}


def task_requirements(task_text: str, cleaned: dict[str, pd.DataFrame]) -> list[dict[str, Any]]:
    """Build the requested-figure denominator directly from task.md clauses."""
    requirements: list[dict[str, Any]] = []
    for clause in intent_clauses(task_text):
        for _, kind in _detect_intents(clause):
            resolved = resolve_requirement(kind, clause, cleaned, context_text=task_text)
            requirements.append({"requirement_id": f"REQ-{len(requirements) + 1:03d}", "type": kind, "evidence": clause.strip(), **resolved})
    if not requirements and re.search(r"plot|figure|visuali[sz]|chart|绘图|图件|可视化", task_text, re.I):
        requirements.append({"requirement_id": "REQ-001", "type": "unknown", "evidence": task_text.strip(), "status": "unresolved", "unresolved_reasons": ["No supported figure type could be determined from the task text."]})
    # Identical intent/evidence duplicates are one request, not extra figures.
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for requirement in requirements:
        key = (requirement["type"], requirement["evidence"])
        if key not in seen:
            seen.add(key)
            unique.append(requirement)
    for index, requirement in enumerate(unique, start=1):
        requirement["requirement_id"] = f"REQ-{index:03d}"
    return unique


def auto_specification(case: dict[str, Any], task_text: str, tables: dict[str, TableData], cleaned: dict[str, pd.DataFrame], units: dict[str, str]) -> dict[str, Any]:
    figures: list[dict[str, Any]] = []
    requirements = task_requirements(task_text, cleaned)
    semantics = statistical_semantics(case)
    significance_requested = bool(re.search(r"significance test|hypothesis test|p[ -]?value|显著性检验|假设检验", task_text, re.I)) and not bool(re.search(r"no significance|without significance|do\s+not\s+(?:perform|conduct|report|include|use)(?:\s+\w+){0,3}\s+(?:a\s+)?(?:significance|hypothesis)|不进行显著|未进行显著|不要.*显著|无需.*显著", task_text, re.I))
    default_ids = {"correlation": "correlation", "time": "time_trend", "distribution": "distribution", "comparison": "group_comparison", "composition": "composition"}
    used_ids: set[str] = set()
    for requirement in requirements:
        if requirement["status"] != "resolved":
            continue
        kind = requirement["type"]
        base: dict[str, Any] = {"source": requirement["source"], "seed": 20261214, "formats": ["png", "svg"], "dpi": 300, "width_in": 7.2, "height_in": 4.5, "requirement_id": requirement["requirement_id"]}
        figure_id = default_ids[kind]
        if figure_id in used_ids:
            figure_id = f"{figure_id}_{requirement['requirement_id'].lower()}"
        used_ids.add(figure_id)
        variables = dict(requirement["variables"])
        if kind == "correlation":
            figure = {**base, "id": figure_id, "type": "correlation", **variables, "statistic": requested_correlation_statistic(task_text)}
        elif kind == "time":
            explicit_mean = bool(re.search(r"\bmean\b|\baverage\b|均值|平均", requirement["evidence"], re.I))
            figure = {**base, "id": figure_id, "type": "time", **variables, "aggregation": "mean" if explicit_mean else "none", "error": "95% CI", "observation_unit": semantics["observation_unit"], "repeat_structure": semantics["repeat_structure"]}
        elif kind == "distribution":
            figure = {**base, "id": figure_id, "type": "distribution", **variables}
        elif kind == "composition":
            figure = {**base, "id": figure_id, "type": "composition", **variables, "aggregation": "count"}
        else:
            figure = {**base, "id": figure_id, "type": "comparison", **variables, "mark": "point", "aggregation": "mean", "error": "95% CI"}
        requirement["figure_id"] = figure_id
        figure["inference"] = {"requested": significance_requested, "design": semantics["design"], "pair_id": semantics["pair_id"], "observation_unit": semantics["observation_unit"], "test": "welch", "multiple": "holm", "style": "p", "semantics_issues": semantics["issues"]}
        figure["units"] = {}
        figure["duplicate_policy"] = "retain"
        figures.append(figure)
    unresolved = [{"requirement_id": item["requirement_id"], "type": item["type"], "evidence": item["evidence"], "reasons": item["unresolved_reasons"]} for item in requirements if item["status"] == "unresolved"]
    return {"version": 1, "seed": 20261214, "max_figures": 6, "figures": figures, "task_requirements": requirements, "unresolved": unresolved}


def apply_filters(frame: pd.DataFrame, filters: list[dict[str, Any]] | None) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    if not filters:
        return frame, []
    result = frame
    records: list[dict[str, Any]] = []
    operations = {"==": lambda a, b: a == b, "!=": lambda a, b: a != b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b, "in": lambda a, b: a.isin(b)}
    for specification in filters:
        column = specification["column"]
        operation = specification.get("op", "==")
        if column not in result or operation not in operations:
            raise DataError(f"Unsupported filter: {specification}")
        before = len(result)
        mask = operations[operation](result[column], specification.get("value"))
        result = result.loc[mask.fillna(False)]
        records.append({"filter": specification, "rows_before": before, "rows_after": int(len(result)), "excluded": int(before - len(result))})
    return result, records


def complete_cases(frame: pd.DataFrame, columns: list[str], category: str | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Return figure-required complete cases with finite numeric measurements.

    Missing and nonfinite exclusion categories are mutually exclusive: a row with
    any missing required field is counted as missing first. Nonfinite counts then
    apply to rows without missing required fields. Source snapshots remain unchanged.
    """
    missing_columns = [column for column in columns if column not in frame.columns]
    if missing_columns:
        raise DataError(f"Columns not found: {missing_columns}")
    missing_mask = frame[columns].isna().any(axis=1)
    nonfinite_masks: dict[str, pd.Series] = {}
    for column in columns:
        series = frame[column]
        if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
            numeric = pd.to_numeric(series, errors="coerce")
            values = numeric.to_numpy(dtype=float, na_value=np.nan)
            nonfinite_masks[column] = pd.Series(series.notna().to_numpy() & ~np.isfinite(values), index=frame.index)
    if nonfinite_masks:
        any_nonfinite = pd.concat(nonfinite_masks.values(), axis=1).any(axis=1)
    else:
        any_nonfinite = pd.Series(False, index=frame.index)
    nonfinite_only_mask = any_nonfinite & ~missing_mask
    valid_mask = ~(missing_mask | any_nonfinite)
    excluded = frame.loc[~valid_mask]
    missing_by_column = {
        column: int(frame.loc[missing_mask, column].isna().sum())
        for column in columns if int(frame.loc[missing_mask, column].isna().sum())
    }
    nonfinite_by_column = {
        column: int((mask & nonfinite_only_mask).sum())
        for column, mask in nonfinite_masks.items() if int((mask & nonfinite_only_mask).sum())
    }
    accounting = {
        "rows_after_filter": int(len(frame)),
        "plotted_rows": int(valid_mask.sum()),
        "excluded_rows": int((~valid_mask).sum()),
        "excluded_missing_rows": int(missing_mask.sum()),
        "excluded_nonfinite_rows": int(nonfinite_only_mask.sum()),
        "missing_by_column": missing_by_column,
        "nonfinite_by_column": nonfinite_by_column,
        "excluded_source_rows": excluded[ROW_ID].astype(int).tolist(),
        "excluded_missing_source_rows": frame.loc[missing_mask, ROW_ID].astype(int).tolist(),
        "excluded_nonfinite_source_rows": frame.loc[nonfinite_only_mask, ROW_ID].astype(int).tolist(),
        "exclusion_precedence": "missing required field first; nonfinite numeric field second",
        "identity": "rows_after_filter = plotted_rows + excluded_missing_rows + excluded_nonfinite_rows",
    }
    if category:
        if category not in columns:
            raise DataError(f"Accounting category {category!r} must be a figure-required column.")
        all_categories = frame.loc[frame[category].notna(), category].drop_duplicates().tolist()
        valid = frame.loc[valid_mask]
        fully_excluded = [value for value in all_categories if not bool((valid[category] == value).any())]

        def excluded_category_value(value: Any) -> Any:
            if isinstance(value, (float, np.floating)) and not math.isfinite(float(value)):
                return str(value)
            return json_safe(value)

        accounting.update({
            "groups_before_exclusion": int(len(all_categories)),
            "groups_plotted": int(valid[category].nunique(dropna=True)),
            "groups_fully_excluded": [excluded_category_value(value) for value in fully_excluded],
        })
    if accounting["rows_after_filter"] != accounting["plotted_rows"] + accounting["excluded_missing_rows"] + accounting["excluded_nonfinite_rows"]:
        raise AssertionError("Observation accounting mismatch")
    return frame.loc[valid_mask].copy(), accounting


def group_statistics(frame: pd.DataFrame, group: str, value: str, error: str = "95% CI") -> pd.DataFrame:
    try:
        from scipy.stats import t as student_t
    except ImportError:
        student_t = None
    records: list[dict[str, Any]] = []
    ordered_groups = frame[group].drop_duplicates().tolist()
    for group_value in ordered_groups:
        subset = frame.loc[frame[group] == group_value]
        values = subset[value].astype(float)
        n = int(values.size)
        mean = float(values.mean()) if n else None
        sd = float(values.std(ddof=1)) if n >= 2 else None
        se = sd / math.sqrt(n) if sd is not None else None
        ci_low = ci_high = None
        if n >= 2 and sd is not None:
            if student_t is None:
                raise DataError("SciPy is required for t-based 95% confidence intervals.")
            half_width = float(student_t.ppf(0.975, df=n - 1)) * se
            ci_low, ci_high = mean - half_width, mean + half_width
        error_low = error_high = None
        normalized_error = error.lower()
        if normalized_error == "sd":
            error_low, error_high = (mean - sd, mean + sd) if sd is not None else (None, None)
        elif normalized_error == "se":
            error_low, error_high = (mean - se, mean + se) if se is not None else (None, None)
        elif normalized_error in {"95% ci", "95%ci"}:
            error_low, error_high = ci_low, ci_high
        elif normalized_error not in {"none", ""}:
            raise DataError(f"Unsupported error definition: {error}")
        records.append({
            "group": json_safe(group_value), "n": n, "mean": mean, "sd": sd, "se": se,
            "ci95_low": ci_low, "ci95_high": ci_high, "error_definition": error,
            "error_low": error_low, "error_high": error_high,
            "median": float(values.median()) if n else None, "min": float(values.min()) if n else None,
            "max": float(values.max()) if n else None,
            "source_rows": ";".join(str(int(row)) for row in subset[ROW_ID]),
        })
    return pd.DataFrame(records)


def time_statistics(frame: pd.DataFrame, time: str, value: str, group: str | None, error: str) -> pd.DataFrame:
    keys = [time] + ([group] if group else [])
    if not frame.duplicated(keys).any():
        result = frame.copy()
        result["n"] = 1
        result["mean"] = result[value].astype(float)
        result["error_definition"] = "none (unaggregated observations)"
        result["source_rows"] = result[ROW_ID].astype(int).astype(str)
        return result.sort_values(keys, kind="stable")
    records: list[pd.DataFrame] = []
    if group:
        for group_value, subset in frame.groupby(group, sort=False, dropna=True):
            stats = group_statistics(subset, time, value, error)
            stats.insert(0, group, group_value)
            records.append(stats)
        return pd.concat(records, ignore_index=True).rename(columns={"group": time})
    stats = group_statistics(frame, time, value, error)
    return stats.rename(columns={"group": time})


def holm_adjust(p_values: list[float]) -> list[float]:
    n = len(p_values)
    order = sorted(range(n), key=lambda index: p_values[index])
    adjusted = [0.0] * n
    running = 0.0
    for rank, index in enumerate(order):
        value = min(1.0, (n - rank) * p_values[index])
        running = max(running, value)
        adjusted[index] = running
    return adjusted


def perform_inference(frame: pd.DataFrame, group: str, value: str, specification: dict[str, Any]) -> dict[str, Any]:
    if not specification or not specification.get("requested", False):
        return {"status": "not_requested", "performed": False, "reason": "No significance test performed: not requested by the task/specification.", "tests": []}
    semantics_issues = specification.get("semantics_issues") or []
    if semantics_issues:
        return {"status": "needs_review", "performed": False, "reason": "No significance test performed: statistical semantics require review: " + " ".join(str(item) for item in semantics_issues), "tests": []}
    design = specification.get("design")
    observation_unit = specification.get("observation_unit")
    if design not in {"independent", "paired"} or not observation_unit:
        return {"status": "needs_review", "performed": False, "reason": "No significance test performed: observation unit and independent/paired design were not established.", "tests": []}
    groups = frame[group].drop_duplicates().tolist()
    if len(groups) < 2:
        return {"status": "needs_review", "performed": False, "reason": "No significance test performed: fewer than two observed groups.", "tests": []}
    try:
        from scipy import stats
    except ImportError:
        return {"status": "needs_review", "performed": False, "reason": "No significance test performed: SciPy unavailable.", "tests": []}
    tests: list[dict[str, Any]] = []
    if design == "paired":
        pair_id = specification.get("pair_id")
        if not pair_id or pair_id not in frame:
            return {"status": "needs_review", "performed": False, "reason": "No significance test performed: paired design lacks a valid pair identifier.", "tests": []}
        if len(groups) != 2:
            return {"status": "needs_review", "performed": False, "reason": "No significance test performed: paired implementation requires exactly two conditions; no unadjusted multi-condition test substituted.", "tests": []}
        if frame.duplicated([pair_id, group]).any():
            return {"status": "needs_review", "performed": False, "reason": "No significance test performed: duplicate pair-condition observations prevent one-to-one pairing.", "tests": []}
        wide = frame.pivot(index=pair_id, columns=group, values=value).dropna()
        if len(wide) < 3:
            return {"status": "needs_review", "performed": False, "reason": "No significance test performed: fewer than three complete pairs.", "tests": []}
        a, b = wide[groups[0]].astype(float), wide[groups[1]].astype(float)
        if np.allclose(a - b, 0):
            return {"status": "needs_review", "performed": False, "reason": "No significance test performed: paired differences have zero variance.", "tests": []}
        shapiro = stats.shapiro(a - b)
        if shapiro.pvalue < 0.05:
            return {"status": "needs_review", "performed": False, "reason": "No paired t-test performed: Shapiro–Wilk check of paired differences was p < 0.05; no unrequested alternative substituted.", "assumption": {"shapiro_p": shapiro.pvalue}, "tests": []}
        result = stats.ttest_rel(a, b)
        pair_records = []
        for pair_value in wide.index:
            source_rows = {
                str(group_value): int(frame.loc[(frame[pair_id] == pair_value) & (frame[group] == group_value), ROW_ID].iloc[0])
                for group_value in groups
            }
            pair_records.append({"pair_id": json_safe(pair_value), "source_rows": source_rows, "difference_first_minus_second": float(wide.loc[pair_value, groups[0]] - wide.loc[pair_value, groups[1]])})
        tests.append({"contrast": [json_safe(groups[0]), json_safe(groups[1])], "test": "paired Student t-test", "n_pairs": int(len(wide)), "statistic": float(result.statistic), "p_value": float(result.pvalue), "p_adjusted": float(result.pvalue), "multiple_comparison": "single contrast", "pairs": pair_records, "assumptions": {"shapiro_difference_p": float(shapiro.pvalue)}})
    else:
        subsets = [frame.loc[frame[group] == item, value].astype(float) for item in groups]
        if any(len(subset) < 3 for subset in subsets):
            return {"status": "needs_review", "performed": False, "reason": "No significance test performed: at least one group has fewer than three observations, so distribution assumptions cannot be checked adequately.", "tests": []}
        if any(subset.nunique() < 2 for subset in subsets):
            return {"status": "needs_review", "performed": False, "reason": "No significance test performed: at least one group has zero variance, so the requested t/ANOVA assumptions and test statistic are not evaluable.", "tests": []}
        shapiro_values = [stats.shapiro(subset).pvalue if len(subset) <= 5000 else None for subset in subsets]
        if any(value is not None and value < 0.05 for value in shapiro_values):
            return {"status": "needs_review", "performed": False, "reason": "No t/ANOVA significance test performed: Shapiro–Wilk check was p < 0.05 in at least one group; no unrequested alternative substituted.", "assumptions": {"shapiro_p_by_group": shapiro_values}, "tests": []}
        requested_test = specification.get("test", "welch")
        if len(groups) > 2 and requested_test == "anova":
            levene = stats.levene(*subsets, center="median")
            if levene.pvalue < 0.05:
                return {"status": "needs_review", "performed": False, "reason": "No ordinary ANOVA performed: Levene check was p < 0.05; no unrequested alternative substituted.", "tests": []}
            omnibus = stats.f_oneway(*subsets)
            tests.append({"contrast": "omnibus", "test": "one-way ANOVA", "statistic": float(omnibus.statistic), "p_value": float(omnibus.pvalue), "p_adjusted": float(omnibus.pvalue), "multiple_comparison": "single omnibus test", "assumptions": {"shapiro_p_by_group": shapiro_values, "levene_p": float(levene.pvalue)}})
        for left in range(len(groups)):
            for right in range(left + 1, len(groups)):
                result = stats.ttest_ind(subsets[left], subsets[right], equal_var=False)
                tests.append({"contrast": [json_safe(groups[left]), json_safe(groups[right])], "test": "Welch two-sample t-test", "n": [int(len(subsets[left])), int(len(subsets[right]))], "statistic": float(result.statistic), "p_value": float(result.pvalue), "multiple_comparison": "Holm within all pairwise contrasts for this figure", "assumptions": {"shapiro_p_by_group": shapiro_values}})
        pairwise_indices = [index for index, test in enumerate(tests) if isinstance(test["contrast"], list)]
        adjusted = holm_adjust([float(tests[index]["p_value"]) for index in pairwise_indices])
        for index, p_adjusted in zip(pairwise_indices, adjusted):
            tests[index]["p_adjusted"] = p_adjusted
    return {"status": "complete", "performed": True, "observation_unit": observation_unit, "design": design, "pair_id": specification.get("pair_id") if design == "paired" else None, "family_size": len([test for test in tests if isinstance(test["contrast"], list)]), "tests": tests}


def correlation_statistic(frame: pd.DataFrame, x: str, y: str, method: str) -> dict[str, Any]:
    if method in {None, "", "none"}:
        return {"requested": False}
    if len(frame) < 3:
        return {"requested": True, "computed": False, "reason": "Fewer than three complete paired observations."}
    try:
        from scipy import stats
    except ImportError:
        return {"requested": True, "computed": False, "reason": "SciPy unavailable."}
    if frame[x].nunique() < 2 or frame[y].nunique() < 2:
        return {"requested": True, "computed": False, "reason": "At least one variable has zero variance."}
    if method == "pearson":
        result = stats.pearsonr(frame[x].astype(float), frame[y].astype(float))
        ci = result.confidence_interval(confidence_level=0.95) if len(frame) >= 4 else None
        return {"requested": True, "computed": True, "method": "Pearson product-moment correlation", "n": int(len(frame)), "estimate": float(result.statistic), "ci95": [float(ci.low), float(ci.high)] if ci else None, "p_value_descriptive_not_inference_annotation": float(result.pvalue)}
    if method == "spearman":
        result = stats.spearmanr(frame[x].astype(float), frame[y].astype(float))
        return {"requested": True, "computed": True, "method": "Spearman rank correlation", "n": int(len(frame)), "estimate": float(result.statistic), "ci95": None}
    raise DataError(f"Unsupported correlation statistic: {method}")


def check_log_values(frame: pd.DataFrame, x: str | None, y: str | None, log_x: bool, log_y: bool) -> None:
    for column, requested, axis in ((x, log_x, "x"), (y, log_y, "y")):
        if requested and column:
            nonpositive = int((pd.to_numeric(frame[column], errors="coerce") <= 0).sum())
            if nonpositive:
                raise DataError(f"Cannot use log {axis}-axis: {nonpositive} non-positive values in {column}; none were removed.")


def _empty_for_type(descriptor: Any) -> Any:
    if isinstance(descriptor, dict):
        kind = descriptor.get("type")
        if kind == "array" or kind == "list":
            return []
        if kind == "object":
            return {}
        if kind in {"number", "integer"}:
            return None
        if kind == "boolean":
            return False
    if isinstance(descriptor, list):
        return []
    return None


def output_contract_closed(contract: Any) -> bool:
    return isinstance(contract, dict) and contract.get("additionalProperties") is False


def nonfinite_json_paths(value: Any, trail: str = "$") -> list[str]:
    """Locate nonfinite numbers, including overflow such as JSON 1e999."""
    if isinstance(value, (float, np.floating)) and not math.isfinite(float(value)):
        return [trail]
    if isinstance(value, dict):
        return [path for key, item in value.items() for path in nonfinite_json_paths(item, f"{trail}.{key}")]
    if isinstance(value, list):
        return [path for index, item in enumerate(value) for path in nonfinite_json_paths(item, f"{trail}[{index}]")]
    return []


def project_output_contract(contract: Any, context: dict[str, Any]) -> tuple[Any, list[str], list[str]]:
    """Project declared fields recursively, retaining only schema-owned values.

    `fields` (the challenge's compact form) and JSON-Schema `properties` are both
    supported. Nested closed objects and array items are projected rather than
    receiving an unfiltered context dictionary.
    """
    missing: list[str] = []
    required_missing: list[str] = []
    unset = object()
    aliases = {
        "caseid": "case_id", "status": "status", "sources": "sources", "provenance": "sources",
        "uncertainty": "uncertainty", "uncertainties": "uncertainty", "limitations": "uncertainty",
        "changerecords": "change_records", "changes": "change_records", "changelog": "change_records",
        "figures": "figures", "plots": "figures", "charts": "figures", "captions": "captions",
        "figurecaptions": "captions", "checks": "checks", "qualitychecks": "checks",
        "plotdata": "plot_data", "statistics": "statistics", "statisticalresults": "statistics",
        "analysisresults": "statistics", "results": "statistics", "environment": "environment",
    }

    def resolve(key: str | None, source: Any) -> Any:
        if source is not unset:
            return source
        if key is None:
            return unset
        normalized = re.sub(r"[^a-z0-9]", "", key.lower())
        target = aliases.get(normalized)
        if target is None:
            target = next((name for name in context if re.sub(r"[^a-z0-9]", "", name.lower()) == normalized), None)
        return context[target] if target is not None else unset

    def note_missing(trail: str, required: bool) -> None:
        missing.append(trail)
        if required:
            required_missing.append(trail)

    def project(node: Any, key: str | None, trail: str, source: Any = unset, required: bool = False) -> Any:
        if isinstance(node, dict) and node.get("required") is True:
            required = True
        if isinstance(node, dict) and "value" in node and len(node) <= 3:
            value = node["value"]
            if value is None:
                note_missing(trail, required)
            return value
        value = resolve(key, source)
        if isinstance(node, dict):
            fields = node.get("fields", node.get("properties"))
            if isinstance(fields, dict):
                parent = value if isinstance(value, dict) else {}
                required_names = node.get("required", []) if isinstance(node.get("required", []), list) else []
                projected = {}
                for name, descriptor in fields.items():
                    child_source = parent[name] if name in parent else unset
                    projected[name] = project(descriptor, name, f"{trail}.{name}", child_source, name in required_names)
                return projected
            if isinstance(fields, list):
                parent = value if isinstance(value, dict) else {}
                required_names = node.get("required", []) if isinstance(node.get("required", []), list) else []
                projected = {}
                for name in fields:
                    name = str(name)
                    child_source = parent[name] if name in parent else unset
                    projected[name] = project({}, name, f"{trail}.{name}", child_source, name in required_names)
                return projected
            kind = node.get("type")
            if kind == "object" and node.get("additionalProperties") is False:
                # With no declared properties, the only legal closed object is {}.
                # Project before returning a source value; this also applies to array items.
                if value is unset or value is None:
                    note_missing(trail, required)
                elif not isinstance(value, dict):
                    note_missing(f"{trail} (expected object)", required)
                return {}
            if kind in {"array", "list"}:
                if value is unset or value is None:
                    note_missing(trail, required)
                    return []
                if not isinstance(value, list):
                    note_missing(f"{trail} (expected array)", required)
                    return []
                items = node.get("items")
                if isinstance(items, dict):
                    return [project(items, None, f"{trail}[{index}]", item) for index, item in enumerate(value)]
                return value
            if value is not unset and value is not None:
                return value
            if value is None or any(keyword in node for keyword in ("type", "description", "required", "format")) or key is not None:
                note_missing(trail, required)
                return _empty_for_type(node)
            return {name: project(descriptor, name, f"{trail}.{name}") for name, descriptor in node.items()}
        if isinstance(node, list):
            if all(isinstance(item, str) for item in node):
                return {item: project({}, item, f"{trail}.{item}") for item in node}
            note_missing(trail, required)
            return []
        if value is not unset and value is not None:
            return value
        if key is not None:
            note_missing(trail, required)
            return _empty_for_type(node)
        return node

    result = project(contract, None, "output_contract")
    return result, sorted(set(missing)), sorted(set(required_missing))


def validate_output_contract(payload: Any, contract: Any) -> tuple[list[str], list[str]]:
    """Recursively check required fields, types, array items, and closed objects."""
    errors: list[str] = []
    required_missing: list[str] = []

    def visit(value: Any, node: Any, trail: str) -> None:
        if not isinstance(node, dict):
            return
        fields = node.get("fields", node.get("properties"))
        if isinstance(fields, (dict, list)):
            if not isinstance(value, dict):
                errors.append(f"{trail}: expected object, observed {type(value).__name__}")
                return
            names = set(fields) if isinstance(fields, dict) else {str(item) for item in fields}
            if node.get("additionalProperties") is False:
                for name in sorted(set(value) - names):
                    errors.append(f"{trail}: additional property is not allowed: {name}")
            required = node.get("required", []) if isinstance(node.get("required", []), list) else []
            for name in required:
                if name not in value or value[name] is None:
                    required_missing.append(f"{trail}.{name}")
                    errors.append(f"{trail}.{name}: required field is missing or null")
            if isinstance(fields, dict):
                for name, descriptor in fields.items():
                    if name in value and value[name] is not None:
                        visit(value[name], descriptor, f"{trail}.{name}")
            return
        kind = node.get("type")
        if value is None:
            return
        if kind in {"array", "list"}:
            if not isinstance(value, list):
                errors.append(f"{trail}: expected array, observed {type(value).__name__}")
                return
            if isinstance(node.get("items"), dict):
                for index, item in enumerate(value):
                    visit(item, node["items"], f"{trail}[{index}]")
        elif kind == "object":
            if not isinstance(value, dict):
                errors.append(f"{trail}: expected object, observed {type(value).__name__}")
            elif node.get("additionalProperties") is False:
                for name in sorted(value):
                    errors.append(f"{trail}: additional property is not allowed: {name}")
        elif kind == "string" and not isinstance(value, str):
            errors.append(f"{trail}: expected string, observed {type(value).__name__}")
        elif kind == "boolean" and not isinstance(value, bool):
            errors.append(f"{trail}: expected boolean, observed {type(value).__name__}")
        elif kind in {"number", "integer"}:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                errors.append(f"{trail}: expected finite {kind}, observed {value!r}")
            elif kind == "integer" and not float(value).is_integer():
                errors.append(f"{trail}: expected integer, observed {value!r}")

    visit(payload, contract, "output_contract")
    return sorted(set(errors)), sorted(set(required_missing))
