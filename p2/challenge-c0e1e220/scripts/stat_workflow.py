#!/usr/bin/env python3
"""Inspect, analyze, finalize, and audit design-aware statistical deliverables.

Runtime contract:
  analyze  --input /input --work /app/work --output /app/output --plan /app/work/analysis-plan.json [--narrative ...] [--contract-values ...]
  inspect  --input /input --work /app/work --output /app/output
  run      --input /input --work /app/work --output /app/output --plan /app/work/analysis-plan.json
  finalize --input /input --work /app/work --output /app/output [--narrative ...] [--contract-values ...]
  validate --input /input --output /app/output

analyze is the single-entry wrapper for inspect/run/finalize/validate; the four
stage commands remain available for diagnosis and fallback.

Only the Agent writes the design plan and contextual narrative. All numerical
fields are written by statcore.py, never transcribed into narrative by hand.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import sqlite3
import sys
import time
import traceback
from typing import Any
from urllib.parse import quote

import numpy as np
import pandas as pd
import scipy

# Allow invocation from any working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import statcore as core

DATA_SUFFIXES = {".csv", ".tsv", ".tab", ".xlsx", ".xls", ".sqlite", ".sqlite3", ".db", ".parquet"}
MISSING = object()
DEFAULT_MISSING_TOKENS = {"", "NA", "N/A", "NaN", "nan", "null", "None", "."}
PROTECTED_FIELDS = {
    "caseid", "status", "sources", "source", "provenance", "uncertainty", "uncertainties", "changerecords", "changerecord",
    "analyses", "analysisresults", "results", "statisticalresults", "statistics", "primaryresults", "dataquality", "quality", "qualityreport",
    "taskresponse", "summary", "conclusion", "conclusions", "interpretation", "interpretations", "artifacts", "figures", "plots",
    "queries", "sql", "sqlqueries", "reproducibility", "reproduction", "environment", "versions", "multiplicity",
    "multiplicityadjustments", "multiplecomparisons", "descriptivestatistics", "inclusionrecords", "cleaningrules", "decisiontable", "workflowerrors",
    "contractmissingfields", "contractvalidationerrors",
}


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(core.clean_json(value), handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    os.replace(temporary, path)


def read_json(path: Path, default: Any = MISSING) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        if default is not MISSING:
            return default
        raise


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def relative(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path)


def safe_input_file(input_root: Path, name: str) -> Path:
    if not isinstance(name, str) or not name:
        raise ValueError("dataset must be a nonempty path relative to the input directory")
    path = (input_root / name).resolve()
    path.relative_to(input_root.resolve())
    if not path.is_file():
        raise FileNotFoundError(f"Input data file not found: {name}")
    if path.is_symlink():
        raise ValueError("Symlinked input data are not accepted")
    return path


def load_case(input_root: Path) -> tuple[dict[str, Any], str]:
    try:
        case = read_json(input_root / "case.json")
        if not isinstance(case, dict):
            return {}, "case.json must contain an object"
        return case, ""
    except Exception as exc:
        return {}, f"Cannot read case.json: {type(exc).__name__}: {exc}"


def case_identifier(case: dict[str, Any]) -> Any:
    for key in ("case_id", "id", "caseId"):
        if key in case:
            return case[key]
    return None


def versions() -> dict[str, Any]:
    result = {
        "python": sys.version.split()[0], "platform": platform.platform(),
        "numpy": np.__version__, "pandas": pd.__version__, "scipy": scipy.__version__,
    }
    try:
        import matplotlib
        result["matplotlib"] = matplotlib.__version__
    except Exception:
        result["matplotlib"] = None
    try:
        import openpyxl
        result["openpyxl"] = openpyxl.__version__
    except Exception:
        result["openpyxl"] = None
    try:
        import statsmodels
        result["statsmodels"] = statsmodels.__version__
    except Exception:
        result["statsmodels"] = None
    try:
        import xlrd
        result["xlrd"] = xlrd.__version__
    except Exception:
        result["xlrd"] = None
    try:
        import pyarrow
        result["pyarrow"] = pyarrow.__version__
    except Exception:
        result["pyarrow"] = None
    return result


def source_manifest(input_root: Path, output_root: Path) -> list[dict[str, Any]]:
    entries = []
    snapshot_root = output_root / "source-snapshot"
    for path in sorted(p for p in input_root.rglob("*") if p.is_file()):
        rel = relative(path, input_root)
        entry: dict[str, Any] = {"path": rel, "source_id": rel, "bytes": path.stat().st_size}
        try:
            entry["sha256"] = sha256_file(path)
            entry["suffix"] = path.suffix.lower()
            entry["role"] = "case" if rel == "case.json" else "task" if rel == "task.md" else "data" if path.suffix.lower() in DATA_SUFFIXES else "document"
            if path.stat().st_size <= 25 * 1024 * 1024 and not path.is_symlink():
                destination = snapshot_root / rel
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination)
                entry["snapshot"] = relative(destination, output_root)
                entry["snapshot_sha256"] = sha256_file(destination)
            else:
                entry["snapshot"] = None
                entry["snapshot_note"] = "Not copied: symlink or source exceeds 25 MiB; original hash retained"
        except Exception as exc:
            entry["error"] = f"{type(exc).__name__}: {exc}"
        entries.append(entry)
    return entries


def profile_frame(frame: pd.DataFrame, max_preview: int = 3) -> dict[str, Any]:
    columns = []
    for name in frame.columns:
        series = frame[name]
        numeric = pd.to_numeric(series, errors="coerce")
        nonfinite = int(np.isinf(numeric.to_numpy(dtype=float, na_value=np.nan)).sum()) if len(series) else 0
        item = {
            "name": str(name), "pandas_dtype": str(series.dtype),
            "missing": int(series.isna().sum()), "nonfinite_numeric": nonfinite,
            "n_unique_including_missing": int(series.nunique(dropna=False)),
            "constant_nonmissing": bool(series.dropna().nunique() <= 1),
        }
        if numeric.notna().any():
            item["numeric_summary"] = core.numeric_summary(numeric[np.isfinite(numeric)].to_numpy())
        columns.append(item)
    preview = frame.head(max_preview).copy()
    preview = preview.astype(object).where(pd.notna(preview), None)
    return {
        "rows": int(len(frame)), "columns": columns,
        "exact_duplicate_rows_beyond_first": int(frame.duplicated().sum()) if len(frame) else 0,
        "exact_duplicate_rows_in_any_group": int(frame.duplicated(keep=False).sum()) if len(frame) else 0,
        "preview_first_rows": preview.to_dict(orient="records"),
        "preview_is_not_a_sample_for_inference": True,
    }


def read_delimited(path: Path, nrows: int | None = None) -> tuple[pd.DataFrame, dict[str, Any]]:
    separator = "\t" if path.suffix.lower() in {".tsv", ".tab"} else ","
    errors = []
    for encoding in ("utf-8-sig", "utf-8", "latin1"):
        try:
            frame = pd.read_csv(path, sep=separator, encoding=encoding, nrows=nrows, low_memory=False)
            return frame, {"encoding": encoding, "separator": separator, "fallback_encodings_tried": errors}
        except UnicodeDecodeError as exc:
            errors.append(f"{encoding}: {exc}")
    # Let pandas expose the final parser/encoding error; no fabricated empty table.
    return pd.read_csv(path, sep=separator, nrows=nrows, low_memory=False), {"encoding": "pandas_default", "separator": separator}


def sqlite_read_only(path: Path) -> sqlite3.Connection:
    uri = "file:" + quote(str(path.resolve())) + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.execute("PRAGMA query_only = ON")
    return connection


def quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def profile_sqlite(path: Path) -> dict[str, Any]:
    connection = sqlite_read_only(path)
    try:
        tables = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        profiles = []
        for table in tables:
            count = int(connection.execute(f"SELECT COUNT(*) FROM {quote_identifier(table)}").fetchone()[0])
            fields = [{"name": row[1], "declared_type": row[2], "not_null": bool(row[3]), "primary_key": bool(row[5])}
                      for row in connection.execute(f"PRAGMA table_info({quote_identifier(table)})")]
            profiles.append({"table": table, "rows": count, "fields": fields})
        return {"status": "success", "tables": profiles, "connection": "URI mode=ro; PRAGMA query_only=ON"}
    finally:
        connection.close()


def profile_sources(input_root: Path, sources: list[dict[str, Any]]) -> dict[str, Any]:
    profiles: dict[str, Any] = {}
    for source in sources:
        rel = source["path"]
        path = input_root / rel
        suffix = path.suffix.lower()
        if suffix not in DATA_SUFFIXES:
            continue
        item: dict[str, Any] = {"source_id": rel, "sha256": source.get("sha256")}
        try:
            if suffix in {".csv", ".tsv", ".tab"}:
                if path.stat().st_size > 50 * 1024 * 1024:
                    frame, metadata = read_delimited(path, nrows=10000)
                    item["profile_truncated"] = True
                else:
                    frame, metadata = read_delimited(path)
                    item["profile_truncated"] = False
                item.update(metadata)
                item.update(profile_frame(frame))
            elif suffix in {".xlsx", ".xls"}:
                book = pd.ExcelFile(path)
                item["sheets"] = {sheet: profile_frame(pd.read_excel(book, sheet_name=sheet)) for sheet in book.sheet_names}
            elif suffix in {".sqlite", ".sqlite3", ".db"}:
                item.update(profile_sqlite(path))
            elif suffix == ".parquet":
                item.update(profile_frame(pd.read_parquet(path)))
            item.setdefault("status", "success")
        except Exception as exc:
            item["status"] = "failed"
            item["error"] = f"{type(exc).__name__}: {exc}"
        profiles[rel] = item
    return profiles


def initial_state(case: dict[str, Any], case_error: str, sources: list[dict[str, Any]], profiles: dict[str, Any]) -> dict[str, Any]:
    uncertainty = ["Analysis has not yet run; result.json is an honest partial, not a completed analysis."]
    if case_error:
        uncertainty.append(case_error)
    if case_identifier(case) is None:
        uncertainty.append("case_id is absent from readable case.json")
    for source_id, profile in profiles.items():
        if profile.get("status") == "failed":
            uncertainty.append(f"Could not profile {source_id}: {profile.get('error')}")
    return {
        "schema_version": "1.0", "case_id": case_identifier(case), "finalized": False,
        "sources": sources, "quality": {"source_profiles": profiles},
        "results": [], "queries": [], "figures": [], "multiplicity": [],
        "uncertainty": uncertainty, "change_records": [{"time": utc_now(), "action": "inspect", "detail": "Sources hashed, snapshots saved where permitted, and contract-complete partial projected"}],
        "narrative": {}, "contract_values": {}, "reproducibility": {"software_versions": versions()},
    }


def normalize_name(name: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def declared_contract_properties(spec: Any) -> dict[str, Any]:
    if not isinstance(spec, dict):
        return {}
    if isinstance(spec.get("properties"), dict):
        return spec["properties"]
    fields = spec.get("fields")
    if isinstance(fields, dict):
        return fields
    if isinstance(fields, list):
        return {str(name): {} for name in fields}
    schema_keys = {"type", "description", "required", "items", "default", "enum", "title", "examples", "additionalProperties"}
    return spec if not (set(spec) & schema_keys) else {}


def deep_get(mapping: Any, dotted: str) -> Any:
    current = mapping
    for part in dotted.split("."):
        if not isinstance(current, dict) or part not in current:
            return MISSING
        current = current[part]
    return current


def base_value(key: str, payload: dict[str, Any], contract_values: dict[str, Any]) -> Any:
    normalized = normalize_name(key)
    if key in contract_values and normalized not in PROTECTED_FIELDS:
        return contract_values[key]
    for candidate, value in contract_values.items():
        if normalize_name(candidate) == normalized and normalized not in PROTECTED_FIELDS:
            return value
    for candidate, value in payload.items():
        if candidate == key or normalize_name(candidate) == normalized:
            return value
    aliases = {
        "summary": "task_response", "conclusion": "task_response", "conclusions": "task_response",
        "interpretation": "task_response", "interpretations": "task_response",
        "analysisresults": "analyses", "statisticalresults": "analyses", "statistics": "analyses",
        "primaryresults": "analyses", "quality": "data_quality", "qualityreport": "data_quality",
        "limitations": "uncertainty", "uncertainties": "uncertainty", "provenance": "sources",
        "source": "sources", "artifacts": "artifacts", "figures": "figures", "plots": "figures",
        "queries": "queries", "sql": "queries", "sqlqueries": "queries",
        "reproduction": "reproducibility", "environment": "reproducibility", "versions": "reproducibility",
        "changerecord": "change_records", "inclusionrecords": "inclusion_records",
        "cleaningrules": "cleaning_rules", "descriptivestatistics": "descriptive_statistics",
        "multiplicityadjustments": "multiplicity", "multiplecomparisons": "multiplicity",
    }
    target = aliases.get(normalized)
    return payload.get(target, MISSING)


def coerce_contract_value(value: Any, expected_type: str | None) -> Any:
    if value is MISSING:
        if expected_type == "array":
            return []
        if expected_type == "object":
            return {}
        return None
    # Do not coerce an incompatible supplied value into an apparently valid
    # type; schema validation records the mismatch and blocks complete.
    return value


def materialize_contract(spec: Any, key: str, payload: dict[str, Any],
                         contract_values: dict[str, Any], missing: list[str], path: str = "",
                         direct_value: Any = MISSING, root_payload: dict[str, Any] | None = None,
                         root_values: dict[str, Any] | None = None) -> Any:
    """Materialize a contract without losing the enclosing value's scope.

    Closed objects contain only declared properties. Open objects retain their
    legal existing fields while declared fields are recursively materialized.
    Array item schemas use the same projection rather than leaking full records.
    """
    root_payload = payload if root_payload is None else root_payload
    root_values = contract_values if root_values is None else root_values
    current_path = f"{path}.{key}" if path and key else key or path

    def resolved_value() -> Any:
        return direct_value if direct_value is not MISSING else base_value(key, payload, contract_values)

    def object_container() -> Any:
        if key in {"", "output_contract"} and direct_value is MISSING:
            return payload
        return resolved_value()

    if isinstance(spec, str):
        expected = spec if spec in {"string", "number", "integer", "boolean", "object", "array", "null"} else None
        value = resolved_value()
        if value is MISSING:
            missing.append(current_path)
        return coerce_contract_value(value, expected)
    if isinstance(spec, list):
        # A list of field names is a common compact output-contract notation.
        if key in {"", "output_contract"} and all(isinstance(item, str) for item in spec):
            return {item: materialize_contract("null", item, payload, contract_values, missing, "",
                                               root_payload=root_payload, root_values=root_values) for item in spec}
        value = resolved_value()
        if value is MISSING:
            missing.append(current_path)
        return coerce_contract_value(value, "array")
    if not isinstance(spec, dict):
        value = resolved_value()
        if value is MISSING:
            missing.append(current_path)
        return coerce_contract_value(value, None)
    if "$use" in spec:
        if normalize_name(key) in PROTECTED_FIELDS:
            value = resolved_value() if direct_value is not MISSING else base_value(key, payload, {})
        else:
            value = deep_get(root_payload, str(spec["$use"]))
            if value is MISSING:
                value = deep_get(root_values, str(spec["$use"]))
        if value is MISSING:
            missing.append(current_path)
            value = None
        return value
    if "const" in spec:
        if normalize_name(key) in PROTECTED_FIELDS:
            value = resolved_value() if direct_value is not MISSING else base_value(key, payload, {})
            if value is MISSING:
                missing.append(current_path)
                value = None
            return value
        return spec["const"]
    if "properties" in spec:
        properties = spec.get("properties", {})
        container = object_container()
        if container is not MISSING and not isinstance(container, dict):
            # Preserve an incompatible supplied value so type validation sees it.
            return container
        nested_payload = container if isinstance(container, dict) else {}
        nested_values = contract_values if key in {"", "output_contract"} and direct_value is MISSING else {}
        value = dict(nested_payload) if spec.get("additionalProperties") is not False else {}
        for name, child in properties.items():
            value[name] = materialize_contract(child, name, nested_payload, nested_values, missing, current_path,
                                               root_payload=root_payload, root_values=root_values)
        # A required name without a property schema is materialized only where
        # additional properties are legal; a closed contract must not gain it.
        if spec.get("additionalProperties") is not False:
            for name in spec.get("required", []):
                if name not in properties:
                    value[name] = materialize_contract("null", name, nested_payload, nested_values, missing, current_path,
                                                       root_payload=root_payload, root_values=root_values)
        return value
    if "fields" in spec:
        fields = spec["fields"]
        container = object_container()
        if container is not MISSING and not isinstance(container, dict):
            return container
        nested_payload = container if isinstance(container, dict) else {}
        nested_values = contract_values if key in {"", "output_contract"} and direct_value is MISSING else {}
        if isinstance(fields, dict):
            return {name: materialize_contract(child, name, nested_payload, nested_values, missing, current_path,
                                               root_payload=root_payload, root_values=root_values)
                    for name, child in fields.items()}
        if isinstance(fields, list):
            return {str(name): materialize_contract("null", str(name), nested_payload, nested_values, missing, current_path,
                                                    root_payload=root_payload, root_values=root_values)
                    for name in fields}
    # Plain mapping notation: {field_name: field_specification}.
    schema_keys = {"type", "description", "required", "items", "default", "enum", "title", "examples", "additionalProperties"}
    if not (set(spec) & schema_keys):
        container = object_container()
        if container is not MISSING and not isinstance(container, dict):
            return container
        nested_payload = container if isinstance(container, dict) else {}
        nested_values = contract_values if key in {"", "output_contract"} and direct_value is MISSING else {}
        return {name: materialize_contract(child, name, nested_payload, nested_values, missing, current_path,
                                           root_payload=root_payload, root_values=root_values)
                for name, child in spec.items()}
    value = resolved_value()
    if value is MISSING and "default" in spec:
        value = spec["default"]
    if value is MISSING:
        missing.append(current_path)
    value = coerce_contract_value(value, spec.get("type"))
    if isinstance(value, dict) and spec.get("additionalProperties") is False:
        # No properties/fields schema reached this branch, so no key is allowed.
        return {}
    if isinstance(value, list) and isinstance(spec.get("items"), dict):
        return [materialize_contract(spec["items"], "", {}, {}, missing, f"{current_path}[{index}]",
                                     direct_value=item, root_payload=root_payload, root_values=root_values)
                for index, item in enumerate(value)]
    return value


def primary_ci_missing(item: dict[str, Any]) -> bool:
    if item.get("status") != "success" or item.get("method") == "descriptive":
        return False
    estimates = item.get("estimates") or []
    if not estimates:
        return False
    estimate = estimates[0]
    if estimate.get("value") is None:
        return False
    interval = estimate.get("ci") or {}
    kind = interval.get("type", "two_sided")
    if kind == "two_sided":
        return interval.get("low") is None or interval.get("high") is None
    if kind == "one_sided_lower":
        return interval.get("low") is None
    if kind == "one_sided_upper":
        return interval.get("high") is None
    return True


def nested_inference_issue(item: dict[str, Any]) -> bool:
    if (item.get("multiplicity") or {}).get("error"):
        return True
    for comparison in item.get("comparisons", []):
        nested = comparison.get("result", {})
        if nested.get("status") != "success" or nested.get("test", {}).get("p_value") is None:
            return True
        if nested.get("estimates") and primary_ci_missing(nested):
            return True
    return False


def aggregate_status(state: dict[str, Any], missing_contract: list[str]) -> str:
    if not state.get("finalized"):
        return "partial"
    results = state.get("results", [])
    if not results:
        return "failed"
    statuses = [item.get("status") for item in results]
    if all(status == "failed" for status in statuses):
        return "failed"
    if state.get("workflow_errors") or missing_contract:
        return "needs_review"
    if any(status in {"failed", "needs_review", "unsupported", "empty_result"} for status in statuses) or missing_contract:
        return "needs_review"
    if any(primary_ci_missing(item) or nested_inference_issue(item) for item in results):
        return "needs_review"
    narrative = state.get("narrative", {})
    narrative_texts = [narrative.get("case_summary")]
    for entry in narrative.get("analyses", {}).values():
        if isinstance(entry, dict):
            narrative_texts.extend([entry.get("practical_interpretation"), entry.get("causal_scope")])
            narrative_texts.extend(entry.get("limitations", []))
    if any(affirmative_interpretation_errors(text, "narrative") for text in narrative_texts):
        return "needs_review"
    if any(affirmative_interpretation_errors(item.get("interpretation"), "interpretation") for item in results):
        return "needs_review"
    return "complete"


def auto_summary(state: dict[str, Any], language: str) -> str:
    if not state.get("results"):
        return "已保存输入快照和质量概览；统计分析尚未执行。" if language == "zh" else "Input snapshots and quality profiles are saved; statistical analyses have not yet run."
    lines = []
    for item in state["results"]:
        lines.append(item.get("interpretation", f"{item.get('analysis_id')}: {item.get('status')}"))
    return "\n".join(lines)


def build_payload(state: dict[str, Any], language: str) -> dict[str, Any]:
    narrative = state.get("narrative", {})
    summary = narrative.get("case_summary") or auto_summary(state, language)
    output_root = Path(state["output_root"])
    artifacts = [{"path": relative(path, output_root), "kind": path.suffix.lower().lstrip("."), "exists": path.exists()}
                 for path in sorted(output_root.rglob("*")) if path.is_file() and path.name != "result.json"]
    descriptive = [item.get("descriptive_statistics") for item in state.get("results", []) if item.get("descriptive_statistics") is not None]
    return {
        "case_id": state.get("case_id"), "status": "partial", "task_response": summary,
        "data_quality": state.get("quality", {}), "analyses": state.get("results", []),
        "results": state.get("results", []), "sources": state.get("sources", []),
        "uncertainty": state.get("uncertainty", []), "change_records": state.get("change_records", []),
        "artifacts": artifacts, "figures": state.get("figures", []), "queries": state.get("queries", []),
        "reproducibility": state.get("reproducibility", {}), "multiplicity": state.get("multiplicity", []),
        "decision_table": state.get("decision_table", []), "workflow_errors": state.get("workflow_errors", []),
        "descriptive_statistics": descriptive, "inclusion_records": "inclusion-records.csv",
        "cleaning_rules": state.get("cleaning_rules", []),
    }


def contract_schema_issues(contract: Any, result: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    schema_keys = {"type", "description", "required", "items", "default", "enum", "title", "examples", "additionalProperties"}

    def child_properties(spec: dict[str, Any]) -> dict[str, Any]:
        if isinstance(spec.get("properties"), dict):
            return spec["properties"]
        fields = spec.get("fields")
        if isinstance(fields, dict):
            return fields
        if isinstance(fields, list):
            return {str(name): {} for name in fields}
        if not (set(spec) & schema_keys):
            return spec
        return {}

    def type_matches(value: Any, expected: Any) -> bool:
        if not expected:
            return True
        choices = expected if isinstance(expected, list) else [expected]
        for kind in choices:
            if kind == "object" and isinstance(value, dict):
                return True
            if kind == "array" and isinstance(value, list):
                return True
            if kind == "string" and isinstance(value, str):
                return True
            if kind == "number" and isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)):
                return True
            if kind == "integer" and isinstance(value, int) and not isinstance(value, bool):
                return True
            if kind == "boolean" and isinstance(value, bool):
                return True
            if kind == "null" and value is None:
                return True
        return False
    def visit(spec: Any, value: Any, path: str, required: bool) -> None:
        if not isinstance(spec, dict):
            return
        if required and value is MISSING:
            issues.append(f"required field missing: {path or '<root>'}")
            return
        if value is MISSING:
            return
        expected = spec.get("type")
        if required and value is None and not expected:
            issues.append(f"required field is unresolved null: {path or '<root>'}")
            return
        if expected and not type_matches(value, expected):
            issues.append(f"type mismatch at {path or '<root>'}: expected {expected}, got {type(value).__name__}")
            return
        if "const" in spec and normalize_name(path.split('.')[-1]) not in PROTECTED_FIELDS and value != spec["const"]:
            issues.append(f"const mismatch at {path}")
        if "enum" in spec and value not in spec["enum"]:
            issues.append(f"enum mismatch at {path}")
        if isinstance(value, dict):
            properties = child_properties(spec)
            required_names = set(spec.get("required", []))
            if spec.get("additionalProperties") is False:
                for name in sorted(set(value) - set(properties)):
                    child_path = f"{path}.{name}" if path else name
                    issues.append(f"additional property not allowed: {child_path}")
            for name in required_names - set(properties):
                child_path = f"{path}.{name}" if path else name
                if name not in value:
                    issues.append(f"required field missing: {child_path}")
                elif value[name] is None:
                    issues.append(f"required field is unresolved null: {child_path}")
            for name, child in properties.items():
                child_path = f"{path}.{name}" if path else name
                visit(child, value.get(name, MISSING), child_path, name in required_names)
        if isinstance(value, list) and isinstance(spec.get("items"), dict):
            for index, item in enumerate(value):
                visit(spec["items"], item, f"{path}[{index}]", True)
    if isinstance(contract, dict):
        visit(contract, result, "", True)
    return issues


def project_result(input_root: Path, work_root: Path, output_root: Path, state: dict[str, Any], language: str) -> dict[str, Any]:
    case, case_error = load_case(input_root)
    payload = build_payload(state, language)
    payload["case_id"] = case_identifier(case)
    payload["contract_missing_fields"] = []
    payload["contract_validation_errors"] = []
    contract = case.get("output_contract", {}) if case else {}
    contract_values = sanitize_contract_values(state.get("contract_values", {}))
    missing: list[str] = []
    custom = materialize_contract(contract, "output_contract", payload, contract_values, missing) if contract else {}
    closed = isinstance(contract, dict) and contract.get("additionalProperties") is False
    properties = declared_contract_properties(contract)

    def allowed(name: str) -> bool:
        return not closed or name in properties

    # A closed contract is an allowlist, including for traceability and audit
    # fields. Full results remain in their runtime artifacts, not as hidden keys.
    result = {} if closed else dict(payload)
    if isinstance(custom, dict):
        result.update(custom)
    elif not closed:
        result["contract_result"] = custom
    if allowed("case_id"):
        result["case_id"] = case_identifier(case)
    if case_error and isinstance(result.get("uncertainty"), list) and case_error not in result["uncertainty"]:
        result["uncertainty"].append(case_error)

    schema_issues = contract_schema_issues(contract, result) if contract else []
    for _ in range(3):
        if allowed("status"):
            result["status"] = aggregate_status(state, missing + schema_issues)
        if allowed("contract_missing_fields"):
            result["contract_missing_fields"] = sorted(set(missing))
        if allowed("contract_validation_errors"):
            result["contract_validation_errors"] = sorted(set(schema_issues))
        revised = contract_schema_issues(contract, result) if contract else []
        if revised == schema_issues:
            break
        schema_issues = revised
    final_status = aggregate_status(state, missing + schema_issues)
    if allowed("status"):
        result["status"] = final_status
    diagnostics = {
        "case_id": case_identifier(case), "status": final_status,
        "contract_missing_fields": sorted(set(missing)),
        "contract_validation_errors": sorted(set(schema_issues)),
        "closed_top_level_contract": closed,
    }
    state["contract_missing_fields"] = diagnostics["contract_missing_fields"]
    state["contract_validation_errors"] = diagnostics["contract_validation_errors"]
    state["contract_status"] = final_status
    state["output_root"] = str(output_root)
    write_json(work_root / "contract-validation.json", diagnostics)
    write_json(output_root / "contract-validation.json", diagnostics)
    write_json(output_root / "result.json", result)
    write_json(work_root / "result-state.json", state)
    return result


def format_number(value: Any) -> str:
    number = core.finite(value)
    if number is None:
        return "NA"
    if number != 0 and (abs(number) < 0.001 or abs(number) >= 10000):
        return f"{number:.3e}"
    return f"{number:.6g}"


def format_p(value: Any) -> str:
    number = core.finite(value)
    if number is None:
        return "p=NA"
    return "p<0.001" if number < 0.001 else f"p={number:.3f}"


def primary_estimate(item: dict[str, Any]) -> dict[str, Any] | None:
    estimates = item.get("estimates") or []
    return estimates[0] if estimates else None


def generate_interpretation(item: dict[str, Any], language: str = "zh") -> str:
    aid = item.get("analysis_id", "analysis")
    if item.get("status") != "success":
        reasons = "; ".join(str(x) for x in item.get("issues", [])) or item.get("error", "not estimated")
        return f"{aid}：状态为 {item.get('status')}，未完成所请求的统计推断。原因：{reasons}。这不表示无效应或无差异。" if language == "zh" else f"{aid}: status={item.get('status')}; requested inference was not completed ({reasons}). This is not evidence of no effect."
    test = item.get("test", {})
    p_adjusted = test.get("p_value_adjusted")
    p_value = p_adjusted if p_adjusted is not None else test.get("p_value")
    estimate = primary_estimate(item)
    alpha = test.get("alpha", 0.05)
    if language == "zh":
        text = f"{aid}：方法为 {item.get('method')}。"
        if estimate:
            unit = estimate.get("unit") or "单位未确认"
            interval = estimate.get("ci", {})
            text += f" 主要估计 {estimate.get('name')}={format_number(estimate.get('value'))} {unit}"
            if interval.get("low") is not None and interval.get("high") is not None:
                text += f"，{100*interval.get('level', .95):g}% CI [{format_number(interval.get('low'))}, {format_number(interval.get('high'))}]（{interval.get('method')}）"
            text += "。"
        if p_value is not None:
            text += f" 检验 {format_p(test.get('p_value'))}"
            if p_adjusted is not None:
                text += f"，{test.get('multiplicity', {}).get('method', 'adjusted')} 校正后 {format_p(p_adjusted)}"
            text += "。"
            if p_value < alpha:
                text += f" 在预设 α={alpha:g} 口径下存在统计学证据；这不等于实际意义重要或因果成立。"
            else:
                text += f" 在预设 α={alpha:g} 口径下未检出统计学差异；这不证明相等或效应为零。"
        else:
            text += " 未得到可解释的推断 p 值。"
        text += " 区间描述所估总体参数的不确定性，不是个体取值范围。实际意义需结合领域阈值；本分析本身不确立因果，因果解释还需研究设计、分配执行与混杂控制证据。"
        return text
    text = f"{aid}: method={item.get('method')}."
    if estimate:
        interval = estimate.get("ci", {})
        text += f" Primary estimate {estimate.get('name')}={format_number(estimate.get('value'))} {estimate.get('unit') or 'unit unconfirmed'}"
        if interval.get("low") is not None and interval.get("high") is not None:
            text += f", {100*interval.get('level', .95):g}% CI [{format_number(interval.get('low'))}, {format_number(interval.get('high'))}] ({interval.get('method')})"
        text += "."
    if p_value is not None:
        text += f" Test {format_p(test.get('p_value'))}"
        if p_adjusted is not None:
            text += f", multiplicity-adjusted {format_p(p_adjusted)}"
        text += ". "
        text += (f"Statistical evidence meets the prespecified α={alpha:g} criterion; this does not establish practical importance or causation." if p_value < alpha else f"No difference was detected at α={alpha:g}; this does not prove equality or zero effect.")
    text += " The interval concerns the population parameter, not an individual-value range. Practical meaning requires a domain threshold; this analysis alone does not establish causation, which additionally requires design, allocation and confounding evidence."
    return text


def append_estimate_table(lines: list[str], estimates: list[dict[str, Any]]) -> None:
    if not estimates:
        return
    lines += ["| estimate | value | unit | interval | method / limitation |", "|---|---:|---|---|---|"]
    for estimate in estimates:
        interval = estimate.get("ci", {}) or {}
        low, high = interval.get("low"), interval.get("high")
        if low is not None or high is not None:
            ci_text = f"{100*interval.get('level', .95):g}% [{format_number(low)}, {format_number(high)}]; {interval.get('type', 'two_sided')}"
        else:
            ci_text = "unavailable"
        note = interval.get("method") or ""
        reason = interval.get("unavailable_reason") or estimate.get("unavailable_reason")
        if reason:
            note += f"; {reason}"
        if estimate.get("limitations"):
            note += f"; {estimate['limitations']}"
        lines.append(f"| {estimate.get('name')} | {format_number(estimate.get('value'))} | {estimate.get('unit') or 'unconfirmed'} | {ci_text} | {note} |")
    lines.append("")


def write_report(output_root: Path, result: dict[str, Any], narrative: dict[str, Any], language: str) -> None:
    report_analyses = result.get("analyses")
    if report_analyses is None:
        report_analyses = read_json(output_root / "analysis-results.json", [])
    diagnostics = read_json(output_root / "contract-validation.json", {})
    lines = ["# 统计分析报告" if language == "zh" else "# Statistical analysis report", "",
             f"- case_id: `{result.get('case_id')}`", f"- status: **{result.get('status')}**", ""]
    if narrative.get("case_summary"):
        lines += [narrative["case_summary"], ""]
    lines += ["## 数据与质量" if language == "zh" else "## Data and quality", ""]
    for source in result.get("sources", []):
        lines.append(f"- `{source.get('path')}`; bytes={source.get('bytes')}; SHA-256=`{source.get('sha256')}`; snapshot=`{source.get('snapshot')}`")
    for rule in result.get("cleaning_rules", []):
        lines.append(f"- {rule.get('analysis_id')}: duplicate={rule.get('duplicate_policy')}; missing={rule.get('missing_policy')}; outliers={rule.get('outlier_policy')}; source_rows={rule.get('source_row_semantics')}")
    lines += ["", "## 分析结果" if language == "zh" else "## Analyses", ""]
    for item in report_analyses:
        lines += [f"### {item.get('analysis_id')}", "", item.get("interpretation", ""), ""]
        lines.append(f"- design: `{item.get('design')}`; outcome: `{item.get('outcome')}`; unit: `{item.get('unit') or 'unconfirmed'}`")
        lines.append(f"- counts: `{json.dumps(item.get('counts', {}), ensure_ascii=False)}`")
        if item.get("issues"):
            lines.append(f"- issues: {'; '.join(item.get('issues', []))}")
        lines.append("")
        append_estimate_table(lines, item.get("estimates", []))
        for comparison in item.get("comparisons", []):
            nested = comparison.get("result", {})
            test = nested.get("test", {})
            lines += [f"#### {comparison.get('comparison')}", "",
                      f"- method: `{nested.get('method')}`; status: **{nested.get('status')}**; raw {format_p(test.get('p_value'))}; adjusted {format_p(test.get('p_value_adjusted'))}; multiplicity: `{test.get('multiplicity', {})}`", ""]
            if nested.get("issues"):
                lines.append(f"- issues: {'; '.join(nested.get('issues', []))}")
            append_estimate_table(lines, nested.get("estimates", []))
        narrative_item = narrative.get("analyses", {}).get(item.get("analysis_id"), {})
        if narrative_item.get("practical_interpretation"):
            lines.append(f"- practical context: {narrative_item['practical_interpretation']}")
        if narrative_item.get("causal_scope"):
            lines.append(f"- causal scope: {narrative_item['causal_scope']}")
        for limitation in narrative_item.get("limitations", []):
            lines.append(f"- limitation: {limitation}")
        if item.get("figure"):
            lines.append(f"- figure: `{item['figure']}`; see the underlying CSV and saved code for numerical verification.")
        lines.append("")
    if result.get("multiplicity"):
        lines += ["## 多重比较" if language == "zh" else "## Multiplicity", ""]
        for entry in result["multiplicity"]:
            lines.append(f"- family=`{entry.get('family')}`; method={entry.get('method')}; m={entry.get('m')}; analysis={entry.get('analysis_id')}; raw {format_p(entry.get('p_value'))}; adjusted {format_p(entry.get('p_value_adjusted'))}")
        lines.append("")
    lines += ["## 不确定性与边界" if language == "zh" else "## Uncertainty and boundaries", ""]
    for uncertainty in result.get("uncertainty", []):
        lines.append(f"- {uncertainty}")
    for missing in result.get("contract_missing_fields", diagnostics.get("contract_missing_fields", [])):
        lines.append(f"- Unresolved output-contract field: `{missing}`")
    for error in result.get("workflow_errors", []) + result.get("contract_validation_errors", diagnostics.get("contract_validation_errors", [])):
        lines.append(f"- {error}")
    lines += ["", "## 复现" if language == "zh" else "## Reproducibility", "",
              "数值由随附 `stat_workflow.py`/`statcore.py` 和 `analysis-plan.json` 生成；行级排除见 `inclusion-records.csv`，SQL 与参数见 `queries.sql` 和 `query-parameters.json`，软件版本见 `environment.json`。" if language == "zh" else "Numbers are generated by the included Python code and analysis plan. See inclusion records, SQL/parameters, and environment.json for reproduction.", ""]
    write_text(output_root / "report.md", "\n".join(lines))


def write_reproduce_script(output_root: Path, language: str = "zh", include_narrative: bool = False,
                           include_contract_values: bool = False) -> None:
    language_arg = f" --language {language}" if language != "zh" else ""
    finalize_args = ""
    if include_narrative:
        finalize_args += " --narrative ./narrative.json"
    if include_contract_values:
        finalize_args += " --contract-values ./contract-values.json"
    text = ("#!/usr/bin/env bash\nset -euo pipefail\nINPUT=\"${1:-/input}\"\n"
            f"python3 stat_workflow.py inspect --input \"$INPUT\" --work ./rebuild-work --output ./rebuild-output{language_arg}\n"
            f"python3 stat_workflow.py run --input \"$INPUT\" --work ./rebuild-work --output ./rebuild-output --plan ./analysis-plan.json{language_arg}\n"
            f"python3 stat_workflow.py finalize --input \"$INPUT\" --work ./rebuild-work --output ./rebuild-output{language_arg}{finalize_args}\n"
            "python3 stat_workflow.py validate --input \"$INPUT\" --output ./rebuild-output\n")
    write_text(output_root / "reproduce.sh", text)


def save_reproducibility(work_root: Path, output_root: Path, input_root: Path,
                         plan: dict[str, Any] | None, seed: int,
                         state: dict[str, Any] | None = None) -> None:
    repro = {"software_versions": versions(), "random_seed": seed,
             "workflow_script_sha256": sha256_file(Path(__file__).resolve()),
             "statcore_script_sha256": sha256_file(Path(core.__file__).resolve()),
             "input_root_at_runtime": str(input_root), "saved_utc": utc_now()}
    write_json(output_root / "environment.json", repro)
    shutil.copy2(Path(__file__).resolve(), output_root / "stat_workflow.py")
    shutil.copy2(Path(core.__file__).resolve(), output_root / "statcore.py")
    if plan is not None:
        write_json(output_root / "analysis-plan.json", plan)
        write_reproduce_script(output_root)
    # During run, the in-memory state may already contain family adjustments
    # that the last per-analysis projection has not persisted. Never replace it
    # with an older disk snapshot.
    if state is None:
        state = read_json(work_root / "result-state.json", {})
    state["reproducibility"] = repro
    write_json(work_root / "result-state.json", state)


def command_inspect(args: argparse.Namespace) -> int:
    input_root, work_root, output_root = Path(args.input).resolve(), Path(args.work).resolve(), Path(args.output).resolve()
    work_root.mkdir(parents=True, exist_ok=True)
    output_root.mkdir(parents=True, exist_ok=True)
    case, case_error = load_case(input_root)
    sources = source_manifest(input_root, output_root)
    profiles = profile_sources(input_root, sources)
    state = initial_state(case, case_error, sources, profiles)
    state["input_root"], state["output_root"] = str(input_root), str(output_root)
    state["language"] = args.language
    write_json(work_root / "source-manifest.json", sources)
    write_json(work_root / "data-profile.json", profiles)
    write_json(output_root / "quality-report.json", profiles)
    template = {
        "seed": 20250308, "max_rows": 10000,
        "decision_table": [{"analysis_id": "replace_me", "question": "exact research question", "outcome": "outcome_column", "outcome_type": "continuous|binary|categorical", "design": "independent|paired|one_sample|correlation", "observation_unit": "experimental unit from dictionary", "unit_id": "optional_unit_column", "group": "optional_group_column", "group_order": ["reference", "comparison"], "pair_id": "required_for_paired", "predictor_unit": "required_for_Pearson", "method": "auto", "outcome_unit": "from dictionary", "family": "optional_primary_family"}],
        "families": [{"id": "optional_primary_family", "method": "holm", "members": ["replace_me"]}],
        "analyses": [{"analysis_id": "replace_me", "dataset": "relative/data.csv", "question": "exact research question", "outcome": "outcome_column", "outcome_type": "continuous", "design": "independent", "observation_unit": "from dictionary", "group": "group_column", "group_order": ["reference", "comparison"], "method": "auto", "outcome_unit": "from dictionary", "alternative": "two-sided", "alpha": 0.05, "duplicate_policy": "retain", "role": "primary"}],
    }
    write_json(work_root / "analysis-plan.template.json", template)
    write_json(work_root / "next-actions.json", {"step": "Read task.md, case.json, data dictionaries and the relevant profile; replace the template with an explicit design plan, then run stat_workflow.py run.", "sources": [{"path": s["path"], "role": s["role"]} for s in sources], "profile_failures": [k for k, v in profiles.items() if v.get("status") == "failed"]})
    result = project_result(input_root, work_root, output_root, state, args.language)
    write_report(output_root, result, {}, args.language)
    save_reproducibility(work_root, output_root, input_root, None, 20250308)
    print(json.dumps({"status": result.get("status", state.get("contract_status", "partial")), "sources": len(sources), "profiled_data_sources": len(profiles), "result": str(output_root / "result.json"), "next": str(work_root / "next-actions.json")}, ensure_ascii=False))
    return 0


def validate_select_sql(sql: str) -> str:
    if not isinstance(sql, str) or not sql.strip():
        raise ValueError("SQL must be a nonempty SELECT statement")
    cleaned = sql.strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].rstrip()
    if ";" in cleaned or "\x00" in cleaned:
        raise ValueError("Exactly one SELECT statement is allowed; stacked statements are rejected")
    if not re.match(r"^(SELECT|WITH)\b", cleaned, flags=re.IGNORECASE):
        raise ValueError("Only SELECT/WITH queries are accepted")
    if re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|VACUUM|PRAGMA)\b", cleaned, flags=re.IGNORECASE):
        raise ValueError("Write/administrative SQL tokens are not accepted in the analysis query")
    return cleaned


def load_dataset(input_root: Path, spec: dict[str, Any], max_rows: int) -> tuple[pd.DataFrame, dict[str, Any], dict[str, Any] | None]:
    dataset = spec.get("dataset")
    path = safe_input_file(input_root, dataset)
    suffix = path.suffix.lower()
    query_record = None
    if suffix in {".csv", ".tsv", ".tab"}:
        frame, metadata = read_delimited(path)
        metadata.update({"source_sha256": sha256_file(path), "source_row_base": 2})
        frame.insert(0, "_source_row", np.arange(2, len(frame)+2))
        return frame, metadata, None
    if suffix in {".xlsx", ".xls"}:
        sheet = spec.get("sheet", 0)
        frame = pd.read_excel(path, sheet_name=sheet)
        frame.insert(0, "_source_row", np.arange(2, len(frame)+2))
        return frame, {"sheet": sheet, "source_sha256": sha256_file(path), "source_row_base": 2}, None
    if suffix == ".parquet":
        frame = pd.read_parquet(path)
        frame.insert(0, "_source_row", np.arange(1, len(frame)+1))
        return frame, {"source_sha256": sha256_file(path), "source_row_base": 1}, None
    if suffix not in {".sqlite", ".sqlite3", ".db"}:
        raise ValueError(f"Unsupported dataset suffix: {suffix}")
    connection = sqlite_read_only(path)
    try:
        if spec.get("sql"):
            sql = validate_select_sql(spec["sql"])
            parameters = spec.get("parameters", {})
            if not isinstance(parameters, dict):
                raise ValueError("SQL parameters must be a named-parameter object")
        elif spec.get("table"):
            table = spec["table"]
            available = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
            if table not in available:
                raise ValueError(f"SQLite table/view is absent: {table}")
            columns = spec.get("columns", ["*"])
            if columns == ["*"]:
                selected = "*"
            else:
                if not isinstance(columns, list) or not columns:
                    raise ValueError("columns must be a nonempty list")
                selected = ", ".join(quote_identifier(str(column)) for column in columns)
            sql = f"SELECT {selected} FROM {quote_identifier(table)}"
            parameters = {}
        else:
            raise ValueError("SQLite analyses require table or SELECT sql")
        bounded = f"SELECT * FROM ({sql}) AS _statkit_bounded LIMIT {int(max_rows)+1}"
        # Authorizer is a second boundary after query_only and SELECT validation.
        def authorizer(action: int, arg1: str | None, arg2: str | None, dbname: str | None, source: str | None) -> int:
            allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
            return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY
        connection.set_authorizer(authorizer)
        frame = pd.read_sql_query(bounded, connection, params=parameters)
        truncated = len(frame) > max_rows
        frame = frame.iloc[:max_rows].copy()
        frame.insert(0, "_source_row", np.arange(1, len(frame)+1))
        query_record = {"dataset": dataset, "sql": sql, "bounded_sql": bounded, "parameters": parameters,
                        "row_limit": max_rows, "returned_rows": len(frame), "truncated": truncated,
                        "connection": "URI mode=ro; query_only; authorizer", "empty_result": frame.empty}
        return frame, {"source_sha256": sha256_file(path), "truncated": truncated, "source_row_base": 1}, query_record
    finally:
        connection.close()


def category_label(value: Any) -> Any:
    """Canonicalize inferred numeric category labels without parsing strings."""
    if pd.isna(value):
        return value
    if isinstance(value, (bool, np.bool_)):
        return str(value)
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)) and math.isfinite(float(value)) and float(value).is_integer():
        return str(int(value))
    return str(value)


def combine_reason(existing: Any, new: str) -> str:
    text = "" if pd.isna(existing) else str(existing)
    return new if not text else text + ";" + new


def numeric_column(frame: pd.DataFrame, name: str, missing_tokens: list[str]) -> tuple[pd.Series, pd.Series, pd.Series]:
    raw = frame[name]
    tokens = set(DEFAULT_MISSING_TOKENS).union(missing_tokens)
    blank_like = raw.isna() | raw.astype(str).str.strip().isin(tokens)
    numeric = pd.to_numeric(raw, errors="coerce")
    invalid = (~blank_like) & numeric.isna()
    nonfinite = pd.Series(np.isinf(numeric.to_numpy(dtype=float, na_value=np.nan)), index=frame.index)
    numeric = numeric.mask(nonfinite)
    return numeric.astype(float), invalid, nonfinite


def prepare_analysis_data(frame: pd.DataFrame, spec: dict[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    data = frame.copy()
    n_raw = len(data)
    design = spec.get("design")
    outcome = spec.get("outcome")
    group = spec.get("group")
    pair_id = spec.get("pair_id")
    unit_id = spec.get("unit_id")
    predictor = spec.get("predictor")
    outcome_type = spec.get("outcome_type", "continuous")
    method = spec.get("method", "auto")
    if design == "paired" and not pair_id:
        raise ValueError("Paired analysis requires pair_id; independent rows cannot be relabelled as pairs")
    required = [outcome]
    if design not in {"one_sample", "correlation"} and method not in {"descriptive"} and group:
        required.append(group)
    if design == "paired":
        required.append(pair_id)
    if design == "correlation":
        required.append(predictor)
    if unit_id:
        required.append(unit_id)
    required = [name for name in dict.fromkeys(required) if name]
    missing_columns = [name for name in required if name not in data.columns]
    if missing_columns:
        raise ValueError(f"Required columns are absent: {missing_columns}")
    records = pd.DataFrame({"analysis_id": spec.get("analysis_id"), "source_row": data["_source_row"], "included": True, "exclusion_reason": ""}, index=data.index)
    missing_tokens = spec.get("missing_tokens", [])
    if not isinstance(missing_tokens, list):
        raise ValueError("missing_tokens must be a list declared from the data dictionary")
    conversion_columns = []
    if outcome_type == "continuous" and outcome:
        conversion_columns.append((outcome, "_outcome"))
    if design == "correlation" and predictor:
        conversion_columns.append((predictor, "_predictor"))
    invalid_counts = {}
    conversion_issue_masks = {}
    for original, derived in conversion_columns:
        data[derived], invalid, nonfinite = numeric_column(data, original, missing_tokens)
        conversion_issue_masks[derived] = invalid | nonfinite
        invalid_counts[original] = {"invalid_numeric": int(invalid.sum()), "nonfinite": int(nonfinite.sum())}
        for mask, reason in ((invalid, f"invalid_numeric:{original}"), (nonfinite, f"nonfinite:{original}")):
            records.loc[mask, "included"] = False
            records.loc[mask, "exclusion_reason"] = records.loc[mask, "exclusion_reason"].map(lambda x: combine_reason(x, reason))
    derived_fields = ((outcome, "_outcome"), (group, "_group"), (pair_id, "_pair"), (unit_id, "_unit"), (predictor, "_predictor"))
    for original, derived in derived_fields:
        if original and derived not in data.columns and original in data.columns:
            data[derived] = data[original] if derived in conversion_issue_masks else data[original].astype(object)
    # Dictionary-declared missing tokens apply consistently to categorical and
    # identifier fields as well as numeric outcomes. Object dtype prevents an
    # integer group label from becoming 1.0 when another row is set to NaN.
    token_set = set(DEFAULT_MISSING_TOKENS).union(missing_tokens)
    for original, derived in derived_fields:
        if original and derived in data.columns and derived not in conversion_issue_masks:
            declared_missing = data[original].isna() | data[original].astype(str).str.strip().isin(token_set)
            if declared_missing.any():
                data.loc[declared_missing, derived] = np.nan
    relevant_derived = []
    if outcome:
        relevant_derived.append("_outcome")
    if design == "correlation" and predictor:
        relevant_derived.append("_predictor")
    if group and design not in {"one_sample", "correlation"}:
        relevant_derived.append("_group")
    if design == "paired":
        relevant_derived.append("_pair")
    for column in relevant_derived:
        mask = data[column].isna()
        if column in conversion_issue_masks:
            # Invalid/nonfinite values already have their specific reason; do not
            # count them a second time as original missing measurements.
            mask = mask & ~conversion_issue_masks[column]
        records.loc[mask, "included"] = False
        records.loc[mask, "exclusion_reason"] = records.loc[mask, "exclusion_reason"].map(lambda x: combine_reason(x, f"missing:{column}"))
    if group and "_group" in data:
        data["_group"] = data["_group"].map(category_label)
    if outcome_type in {"binary", "categorical"} and "_outcome" in data:
        data["_outcome"] = data["_outcome"].map(category_label)
    group_order = spec.get("group_order")
    if group_order is not None:
        if not isinstance(group_order, list):
            raise ValueError("group_order must explicitly list reference/comparison levels")
        group_order = [category_label(value) for value in group_order]
        if len(set(group_order)) != len(group_order):
            raise ValueError("group_order levels must be unique")
        if group and "_group" in data:
            mask = data["_group"].notna() & ~data["_group"].isin(group_order)
            records.loc[mask, "included"] = False
            records.loc[mask, "exclusion_reason"] = records.loc[mask, "exclusion_reason"].map(lambda x: combine_reason(x, "group_not_registered"))
    # Exact-row means every original source field, not only analysis columns.
    # The synthetic source-row ordinal is the sole excluded field.
    duplicate_subset = [column for column in frame.columns if column != "_source_row"]
    duplicate_mask_all = data.duplicated(subset=duplicate_subset, keep=False) if duplicate_subset else pd.Series(False, index=data.index)
    duplicate_policy = spec.get("duplicate_policy", "retain")
    duplicates_removed = 0
    if duplicate_policy == "exact_row_keep_first":
        if Path(str(spec.get("dataset", ""))).suffix.lower() in {".sqlite", ".sqlite3", ".db"}:
            full_table = bool(spec.get("table")) and not spec.get("sql") and spec.get("columns", ["*"]) == ["*"]
            if not full_table:
                raise ValueError("exact_row_keep_first requires every original source field; SQLite SELECT/column projections are insufficient. Use a full table extract or retain records")
        if design in {"paired", "repeated", "clustered"}:
            raise ValueError("Exact-row deduplication is forbidden for paired/repeated/clustered designs without a higher-level deduplication model")
        if not spec.get("duplicate_justification"):
            raise ValueError("exact_row_keep_first requires duplicate_justification tied to the data provenance")
        duplicate = data.duplicated(subset=duplicate_subset, keep="first")
        records.loc[duplicate, "included"] = False
        records.loc[duplicate, "exclusion_reason"] = records.loc[duplicate, "exclusion_reason"].map(lambda x: combine_reason(x, "explicit_exact_duplicate_keep_first"))
        duplicates_removed = int(duplicate.sum())
    elif duplicate_policy != "retain":
        raise ValueError("duplicate_policy must be retain or exact_row_keep_first")
    # Paired rows must form exactly one observation per condition and pair.
    if design == "paired":
        if not pair_id:
            raise ValueError("Paired analysis requires pair_id; independent rows cannot be relabelled as pairs")
        if not group_order or len(group_order) != 2:
            raise ValueError("Paired analysis requires exactly two group_order levels")
        eligible = records["included"]
        counts = data.loc[eligible].groupby(["_pair", "_group"], dropna=False).size()
        pair_counts = data.loc[eligible].groupby("_pair")["_group"].agg(list)
        valid_pairs = {pair for pair, levels in pair_counts.items() if len(levels) == 2 and set(levels) == set(group_order)}
        bad_pair = eligible & ~data["_pair"].isin(valid_pairs)
        records.loc[bad_pair, "included"] = False
        records.loc[bad_pair, "exclusion_reason"] = records.loc[bad_pair, "exclusion_reason"].map(lambda x: combine_reason(x, "incomplete_or_duplicate_pair"))
    # Declared unit IDs can contradict an independence assumption.
    repeated_units = 0
    missing_unit_ids = 0
    if unit_id:
        missing_unit_ids = int((records["included"] & data["_unit"].isna()).sum())
    if unit_id and design in {"independent", "correlation", "one_sample"}:
        eligible = records["included"] & data["_unit"].notna()
        repeated_units = int((data.loc[eligible].groupby("_unit").size() > 1).sum())
    counts = {
        "raw_rows": int(n_raw), "included_rows": int(records["included"].sum()),
        "excluded_rows": int((~records["included"]).sum()),
        "rows_with_invalid_numeric": sum(value["invalid_numeric"] for value in invalid_counts.values()),
        "rows_with_nonfinite": sum(value["nonfinite"] for value in invalid_counts.values()),
        "rows_with_missing_required": int(records["exclusion_reason"].str.contains("missing:", regex=False).sum()),
        "exact_duplicate_rows_in_full_source_record": int(duplicate_mask_all.sum()),
        "duplicate_key_fields": duplicate_subset,
        "duplicates_removed_by_explicit_rule": duplicates_removed,
        "repeated_unit_ids_under_independence": repeated_units,
        "missing_declared_unit_ids": missing_unit_ids,
        "conversion_diagnostics": invalid_counts,
    }
    counts["exclusion_reasons"] = {str(reason): int(count) for reason, count in records.loc[~records["included"], "exclusion_reason"].value_counts().items()}
    if group and "_group" in data:
        counts["included_by_group"] = {str(key): int(value) for key, value in data.loc[records["included"]].groupby("_group").size().items()}
    if design == "paired":
        counts["complete_pairs"] = int(data.loc[records["included"], "_pair"].nunique())
    cleaning = {"analysis_id": spec.get("analysis_id"), "duplicate_policy": duplicate_policy,
                "duplicate_justification": spec.get("duplicate_justification"),
                "duplicate_key_fields": duplicate_subset,
                "source_row_semantics": "source row/line for files; query-result ordinal for SQLite unless a stable key is selected",
                "missing_policy": "Analysis-specific observed values only; no zero filling or mean imputation; every exclusion is listed in inclusion-records.csv",
                "outlier_policy": "IQR flags are descriptive only; legitimate extreme observations remain included",
                "counts": counts}
    return data, records, cleaning


def outlier_records(data: pd.DataFrame, records: pd.DataFrame, spec: dict[str, Any]) -> list[dict[str, Any]]:
    if spec.get("outcome_type", "continuous") != "continuous" or "_outcome" not in data:
        return []
    rows = []
    eligible = records["included"]
    groups = [("overall", data.loc[eligible])]
    if "_group" in data:
        groups = [(str(level), part) for level, part in data.loc[eligible].groupby("_group")]
    for level, part in groups:
        values = part["_outcome"].dropna().to_numpy(dtype=float)
        if len(values) < 4:
            continue
        q1, q3 = np.quantile(values, [0.25, 0.75])
        iqr = q3-q1
        low, high = q1-1.5*iqr, q3+1.5*iqr
        selected = part[(part["_outcome"] < low) | (part["_outcome"] > high)]
        for index, row in selected.iterrows():
            rows.append({"analysis_id": spec.get("analysis_id"), "source_row": int(row["_source_row"]), "group": level,
                         "variable": spec.get("outcome"), "value": float(row["_outcome"]),
                         "lower_iqr_fence": float(low), "upper_iqr_fence": float(high), "action": "retained"})
    return rows


def descriptive_for_result(data: pd.DataFrame, records: pd.DataFrame, spec: dict[str, Any]) -> list[dict[str, Any]]:
    included = data.loc[records["included"]]
    output = []
    if spec.get("outcome_type", "continuous") == "continuous" and "_outcome" in included:
        if "_group" in included:
            for level, part in included.groupby("_group"):
                output.append({"group": str(level), **core.numeric_summary(part["_outcome"])})
        else:
            output.append({"group": "overall", **core.numeric_summary(included["_outcome"])})
    elif "_outcome" in included:
        grouped = included.groupby("_group") if "_group" in included else [("overall", included)]
        for keys, part in grouped:
            counts = part["_outcome"].astype(str).value_counts(dropna=False)
            for level, count in counts.items():
                output.append({"group": str(keys), "category": level, "n": int(count), "proportion": float(count/len(part)) if len(part) else None})
    return output


def unsupported_result(spec: dict[str, Any], reason: str, counts: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"analysis_id": spec.get("analysis_id"), "question": spec.get("question"), "design": spec.get("design"),
            "outcome": spec.get("outcome"), "unit": spec.get("outcome_unit"), "method": spec.get("method", "auto"),
            "status": "unsupported", "issues": [reason], "counts": counts or {}, "estimates": [],
            "test": {"statistic": None, "p_value": None, "alpha": spec.get("alpha", 0.05)}}


def design_method_error(spec: dict[str, Any]) -> str | None:
    design, method = spec.get("design"), spec.get("method", "auto")
    outcome_type = spec.get("outcome_type", "continuous")
    if design in {"repeated", "clustered", "hierarchical"}:
        return None  # The explicit unsupported-design path handles these honestly.
    if method == "descriptive":
        return None
    if design in {"paired", "one_sample", "correlation"} and outcome_type != "continuous":
        return f"Unsupported design×outcome_type: {design} currently supports continuous outcomes only; paired categorical and one-sample categorical estimands are not substituted with rank/t methods"
    allowed = {
        "one_sample": {"auto", "one_sample_t"},
        "correlation": {"pearson", "spearman"},
        "paired": {"auto", "paired_t", "wilcoxon"},
    }
    if design == "independent":
        if outcome_type == "continuous":
            allowed_methods = {"auto", "welch", "welch_t", "mann_whitney", "anova", "one_way_anova", "kruskal"}
        elif outcome_type in {"binary", "categorical"}:
            allowed_methods = {"auto", "fisher", "chi_square"}
        else:
            return f"Unsupported outcome_type for independent design: {outcome_type}"
    elif design in allowed:
        allowed_methods = allowed[design]
    else:
        return f"Unsupported design: {design}"
    if method not in allowed_methods:
        return f"Incompatible design×method: design={design}, outcome_type={outcome_type}, method={method}; allowed={sorted(allowed_methods)}"
    if design == "correlation" and method == "auto":
        return "Correlation requires an explicit pearson or spearman estimand; auto substitution is forbidden"
    return None


def execute_analysis(input_root: Path, spec: dict[str, Any], max_rows: int, seed: int,
                     output_root: Path) -> tuple[dict[str, Any], pd.DataFrame | None, pd.DataFrame | None, dict[str, Any] | None, list[dict[str, Any]], dict[str, Any] | None]:
    required = ["analysis_id", "dataset", "design", "method"]
    absent = [key for key in required if key not in spec]
    if absent:
        raise ValueError(f"Analysis specification lacks {absent}")
    alpha = float(spec.get("alpha", 0.05))
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    alternative = spec.get("alternative", "two-sided")
    if alternative not in {"two-sided", "greater", "less"}:
        raise ValueError("alternative must be two-sided, greater, or less")
    compatibility_error = design_method_error(spec)
    if compatibility_error:
        raise ValueError(compatibility_error)
    frame, metadata, query = load_dataset(input_root, spec, max_rows)
    base = {"analysis_id": spec["analysis_id"], "question": spec.get("question"), "dataset": spec.get("dataset"),
            "design": spec.get("design"), "observation_unit": spec.get("observation_unit"), "outcome": spec.get("outcome"),
            "predictor": spec.get("predictor"), "predictor_unit": spec.get("predictor_unit"),
            "outcome_type": spec.get("outcome_type", "continuous"),
            "unit": spec.get("outcome_unit"), "role": spec.get("role", "primary"), "alpha": alpha,
            "source_metadata": metadata}
    if frame.empty:
        base.update({"status": "empty_result", "method": spec.get("method"), "issues": ["The source/query returned zero rows; no scientific no-effect conclusion is drawn"],
                     "counts": {"raw_rows": 0}, "test": {"statistic": None, "p_value": None, "alpha": alpha}, "estimates": []})
        return base, None, None, query, [], None
    if metadata.get("truncated"):
        base["status"] = "needs_review"
        base["issues"] = [f"Bounded query was truncated at {max_rows} rows; inference on a silently truncated sample is not permitted"]
        base["counts"] = {"raw_rows": len(frame)}
        base["method"] = spec.get("method")
        base["test"] = {"statistic": None, "p_value": None, "alpha": alpha}
        return base, None, None, query, [], None
    data, records, cleaning = prepare_analysis_data(frame, spec)
    design = spec.get("design")
    method = spec.get("method", "auto")
    unit_id = spec.get("unit_id")
    outcome_type = spec.get("outcome_type", "continuous")
    unit = spec.get("outcome_unit")
    issues = []
    repeated_units = cleaning["counts"]["repeated_unit_ids_under_independence"]
    missing_units = cleaning["counts"].get("missing_declared_unit_ids", 0)
    independence_design = design in {"independent", "correlation", "one_sample"}
    if method != "descriptive" and independence_design and (repeated_units or (unit_id and missing_units)):
        reasons = []
        if repeated_units:
            reasons.append(f"{repeated_units} declared observation-unit IDs repeat under an independence-requiring design")
        if unit_id and missing_units:
            reasons.append(f"{missing_units} included rows lack the declared unit ID, so independence cannot be fully checked")
        unsupported = unsupported_result(spec, "; ".join(reasons), cleaning["counts"])
        unsupported.update(base)
        unsupported["status"] = "needs_review"
        unsupported["descriptive_statistics"] = descriptive_for_result(data, records, spec)
        return unsupported, data, records, query, outlier_records(data, records, spec), cleaning
    if design in {"repeated", "clustered", "hierarchical"}:
        result = unsupported_result(spec, "This design requires a repeated-measures/multilevel model not implemented in this Skill; observations are not treated as independent", cleaning["counts"])
        result.update(base)
        result["status"] = "unsupported"
        result["descriptive_statistics"] = descriptive_for_result(data, records, spec)
        return result, data, records, query, outlier_records(data, records, spec), cleaning
    included = data.loc[records["included"]].copy()
    group_order = [category_label(x) for x in (spec.get("group_order") or [])]
    bootstrap = int(spec.get("bootstrap", 500))
    local_seed = int(spec.get("seed", seed))
    if method == "descriptive":
        result = dict(base)
        result.update({"method": "descriptive", "status": "success", "issues": [], "counts": cleaning["counts"],
                       "descriptive_statistics": descriptive_for_result(data, records, spec), "estimates": [],
                       "test": {"statistic": None, "p_value": None, "alpha": alpha}})
    elif design == "one_sample" or method == "one_sample_t":
        values = included["_outcome"].to_numpy(dtype=float)
        result = dict(base, **core.one_sample_t(values, null_value=float(spec.get("null_value", 0)), alpha=alpha, alternative=alternative, unit=unit))
        result["counts"] = cleaning["counts"]
        result["descriptive_statistics"] = descriptive_for_result(data, records, spec)
    elif design == "correlation" or method in {"pearson", "spearman"}:
        selected = "pearson" if method in {"auto", "pearson"} else "spearman"
        slope_unit = f"{unit}/{spec.get('predictor_unit')}" if unit and spec.get("predictor_unit") else None
        result = dict(base, **core.correlation(included["_predictor"].to_numpy(dtype=float), included["_outcome"].to_numpy(dtype=float),
                                                method=selected, alpha=alpha, alternative=alternative, seed=local_seed, bootstrap=bootstrap, slope_unit=slope_unit))
        result["counts"] = cleaning["counts"]
    elif outcome_type in {"binary", "categorical"} and design == "independent":
        if not group_order:
            raise ValueError("Categorical independent analysis requires explicit group_order")
        outcome_order = [category_label(x) for x in (spec.get("outcome_order") or [])]
        if len(set(outcome_order)) != len(outcome_order):
            raise ValueError("outcome_order levels must be unique")
        table_frame = included.assign(_outcome=included["_outcome"].astype(str))
        if outcome_order:
            unregistered = sorted(set(table_frame["_outcome"]) - set(outcome_order))
            if unregistered:
                raise ValueError(f"Unregistered categorical outcome levels would be silently omitted: {unregistered}; revise outcome_order or explicitly redefine the analysis population")
        # Auto is shape-routed only after the registered scientific levels are
        # known.  Explicit Fisher remains strict; explicit chi_square keeps its
        # original behaviour.  No observed R×C table is replaced by an exact
        # test that statcore does not implement.
        categories = outcome_order or sorted(table_frame["_outcome"].unique().tolist())
        selected_categorical = method
        if method == "auto":
            selected_categorical = "fisher" if len(group_order) == 2 and len(categories) == 2 else "chi_square"
        if selected_categorical == "fisher":
            if len(group_order) != 2 or len(outcome_order) != 2:
                raise ValueError("Fisher 2×2 requires two group_order and two outcome_order levels (non-event, event)")
            table = []
            for level in group_order:
                part = table_frame[table_frame["_group"] == level]
                table.append([int((part["_outcome"] == category).sum()) for category in outcome_order])
            result = dict(base, **core.fisher_binary(table, group_order, outcome_order, alpha=alpha, alternative=alternative))
        elif selected_categorical == "chi_square":
            table = []
            for level in group_order:
                part = table_frame[table_frame["_group"] == level]
                table.append([int((part["_outcome"] == category).sum()) for category in categories])
            result = dict(base, **core.chi_square_independence(table, alpha=alpha, seed=local_seed, bootstrap=bootstrap))
            result["group_labels"], result["outcome_labels"] = group_order, categories
            if method == "auto":
                result["selection_rule"] = "auto uses Fisher only for a registered 2×2 table; all other independent R×C tables use the existing chi-square route and sparsity rules"
        else:
            raise ValueError(f"Unsupported categorical method: {method}")
        observed_table = np.asarray(result.get("table", []), dtype=int)
        if observed_table.size:
            if int(observed_table.sum()) != len(included):
                raise RuntimeError("Contingency-table total does not match included row count")
            for row_index, level in enumerate(group_order):
                expected_n = int((included["_group"] == level).sum())
                if int(observed_table[row_index].sum()) != expected_n:
                    raise RuntimeError(f"Contingency-table margin does not match included n for group {level}")
        result["counts"] = cleaning["counts"]
        result["descriptive_statistics"] = descriptive_for_result(data, records, spec)
    elif design == "paired":
        if len(group_order) != 2:
            raise ValueError("Paired analysis needs exactly two explicitly ordered conditions")
        wide = included.pivot(index="_pair", columns="_group", values="_outcome")
        if wide.empty or not set(group_order).issubset(wide.columns):
            result = dict(base)
            result.update({"method": method, "status": "needs_review",
                           "issues": ["No complete pair contains both registered conditions; paired inference is not computed"],
                           "test": {"statistic": None, "p_value": None, "alpha": alpha}, "estimates": []})
        else:
            differences = (wide[group_order[1]] - wide[group_order[0]]).dropna().to_numpy(dtype=float)
            if method in {"auto", "paired_t"}:
                result = dict(base, **core.paired_t(differences, alpha=alpha, alternative=alternative, unit=unit,
                                                     direction=f"{group_order[1]} - {group_order[0]}"))
            elif method == "wilcoxon":
                result = dict(base, **core.wilcoxon_paired(differences, alpha=alpha, alternative=alternative, seed=local_seed, bootstrap=bootstrap))
                for estimate in result.get("estimates", []):
                    if estimate.get("name") == "median_paired_difference":
                        estimate["unit"] = unit
            else:
                raise ValueError(f"Unsupported paired method: {method}")
        result["counts"] = cleaning["counts"]
        result["descriptive_statistics"] = descriptive_for_result(data, records, spec)
    elif design == "independent" and outcome_type == "continuous":
        if not group_order:
            raise ValueError("Independent comparison requires explicit group_order; column names do not define the design")
        arrays = [included.loc[included["_group"] == level, "_outcome"].to_numpy(dtype=float) for level in group_order]
        observed_levels = set(included["_group"].dropna())
        if len(observed_levels) < 2:
            result = dict(base)
            result.update({"method": method, "status": "needs_review", "issues": ["Fewer than two registered groups have eligible observations"],
                           "counts": cleaning["counts"], "descriptive_statistics": descriptive_for_result(data, records, spec),
                           "test": {"statistic": None, "p_value": None, "alpha": alpha}, "estimates": []})
        elif len(group_order) == 2:
            if method in {"auto", "welch", "welch_t"}:
                result = dict(base, **core.welch_two_sample(arrays[1], arrays[0], group_order[1], group_order[0], alpha=alpha, alternative=alternative, unit=unit))
            elif method == "mann_whitney":
                result = dict(base, **core.mann_whitney(arrays[1], arrays[0], alpha=alpha, alternative=alternative, seed=local_seed, bootstrap=bootstrap))
                for estimate in result.get("estimates", []):
                    if estimate.get("name") == "hodges_lehmann_pairwise_difference":
                        estimate["unit"] = unit
            else:
                raise ValueError("Three-group data cannot be forced into a two-sample method; for k=2 use auto/welch/mann_whitney")
        else:
            if method in {"mann_whitney", "welch", "welch_t", "paired_t"}:
                raise ValueError(f"Method {method} is incompatible with {len(group_order)} groups")
            if method == "kruskal":
                result = dict(base, **core.kruskal_independent(arrays, group_order, alpha=alpha, seed=local_seed, bootstrap=bootstrap, unit=unit))
            else:
                selected = method
                if method == "auto":
                    ratio = core.distribution_diagnostics(arrays, group_order)["variance_ratio_max_over_min"]
                    selected = "welch" if ratio is None or ratio > 4 else "anova"
                if selected not in {"welch", "anova", "one_way_anova"}:
                    raise ValueError(f"Unsupported multi-group method: {method}")
                result = dict(base, **core.anova_independent(arrays, group_order, method="welch" if selected == "welch" else "anova", alpha=alpha, unit=unit))
                result["selection_rule"] = "auto uses Welch ANOVA when variance ratio >4 or a zero variance prevents weighting; otherwise ordinary one-way ANOVA. Normality/Levene p-values alone do not select the test." if method == "auto" else "User-registered method"
        result["counts"] = cleaning["counts"]
        result["descriptive_statistics"] = descriptive_for_result(data, records, spec)
    else:
        result = unsupported_result(spec, f"No supported method for design={design}, outcome_type={outcome_type}, method={method}", cleaning["counts"])
        result.update(base)
        result["status"] = "unsupported"
    # Unit, CI and design uncertainties are visible in status rather than hidden in prose.
    if primary_ci_missing(result):
        result["status"] = "needs_review"
        issues.append("The primary estimate lacks its required CI; this analysis cannot be finalized as complete")
    if result.get("method") == "pearson_correlation" and not spec.get("predictor_unit"):
        result["status"] = "needs_review"
        issues.append("predictor_unit is required to bind the reported y-on-x slope unit")
    if outcome_type == "continuous" and not unit and method != "descriptive":
        result["status"] = "needs_review"
        issues.append("Outcome unit is not confirmed; numerical estimates are shown but substantive interpretation requires review")
    if not spec.get("observation_unit") and method != "descriptive":
        result["status"] = "needs_review"
        issues.append("Observation unit is not declared in the analysis plan")
    if not spec.get("question") and method != "descriptive":
        result["status"] = "needs_review"
        issues.append("Research question is not declared; the workflow does not infer it from column names")
    result["issues"] = list(result.get("issues", [])) + issues
    result["cleaning"] = cleaning
    return result, data, records, query, outlier_records(data, records, spec), cleaning


def make_figure(output_root: Path, result: dict[str, Any], data: pd.DataFrame | None,
                records: pd.DataFrame | None, spec: dict[str, Any], seed: int) -> dict[str, Any] | None:
    if data is None or records is None or not records["included"].any():
        return None
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        included = data.loc[records["included"]]
        figure, axis = plt.subplots(figsize=(7.2, 4.6))
        rng = np.random.default_rng(seed)
        design = spec.get("design")
        method = result.get("method")
        outcome_type = spec.get("outcome_type", "continuous")
        if design == "correlation":
            axis.scatter(included["_predictor"], included["_outcome"], s=18, alpha=0.65)
            if method == "pearson_correlation" and len(included) >= 2:
                slope, intercept = np.polyfit(included["_predictor"].astype(float), included["_outcome"].astype(float), 1)
                grid = np.linspace(float(included["_predictor"].min()), float(included["_predictor"].max()), 100)
                axis.plot(grid, intercept+slope*grid, color="darkred", linewidth=1.2, label="linear fit")
                axis.legend()
            axis.set_xlabel(str(spec.get("predictor")))
            axis.set_ylabel(f"{spec.get('outcome')} ({spec.get('outcome_unit') or 'unit unconfirmed'})")
        elif design == "paired":
            order = [category_label(x) for x in (spec.get("group_order") or [])]
            wide = included.pivot(index="_pair", columns="_group", values="_outcome")
            shown = wide.iloc[:50]
            for _, row in shown.iterrows():
                axis.plot([0, 1], [row[order[0]], row[order[1]]], color="steelblue", alpha=0.35, linewidth=0.8)
            axis.set_xticks([0, 1], order)
            axis.set_ylabel(f"{spec.get('outcome')} ({spec.get('outcome_unit') or 'unit unconfirmed'})")
            axis.set_title(f"Paired observations (up to 50 of {len(wide)} pairs)")
        elif outcome_type == "continuous" and "_group" in included:
            order = [category_label(x) for x in (spec.get("group_order") or [])]
            arrays = [included.loc[included["_group"] == level, "_outcome"].dropna().to_numpy(dtype=float) for level in order]
            axis.boxplot(arrays, tick_labels=order, showmeans=True)
            for index, values in enumerate(arrays, start=1):
                shown = values if len(values) <= 100 else rng.choice(values, 100, replace=False)
                jitter = rng.uniform(-0.06, 0.06, len(shown))
                axis.scatter(np.full(len(shown), index)+jitter, shown, s=9, alpha=0.35)
            axis.set_ylabel(f"{spec.get('outcome')} ({spec.get('outcome_unit') or 'unit unconfirmed'})")
            axis.set_xlabel(str(spec.get("group")))
        elif outcome_type == "continuous":
            axis.hist(included["_outcome"].dropna().astype(float), bins="auto", color="steelblue", alpha=0.8)
            axis.set_xlabel(f"{spec.get('outcome')} ({spec.get('outcome_unit') or 'unit unconfirmed'})")
            axis.set_ylabel("Count")
        else:
            table = pd.crosstab(included["_group"], included["_outcome"])
            table.plot(kind="bar", stacked=True, ax=axis, colormap="viridis")
            axis.set_ylabel("Count")
            axis.set_xlabel(str(spec.get("group")))
            axis.tick_params(axis="x", rotation=0)
        if not axis.get_title():
            axis.set_title(str(spec.get("analysis_id")))
        axis.text(0.01, -0.20, "Points/observations are not deduplicated by this plot; see inclusion records.", transform=axis.transAxes, fontsize=8)
        figure.tight_layout()
        filename = f"figure-{re.sub(r'[^A-Za-z0-9_.-]', '_', str(spec.get('analysis_id')))}.png"
        path = output_root / filename
        figure.savefig(path, dpi=150, bbox_inches="tight")
        plt.close(figure)
        return {"analysis_id": spec.get("analysis_id"), "path": filename, "kind": "data Figure (PNG)",
                "caption": f"{spec.get('question') or spec.get('analysis_id')}; groups/axes follow the registered plan; valid extreme values are retained.",
                "sha256": sha256_file(path)}
    except Exception as exc:
        return {"analysis_id": spec.get("analysis_id"), "path": None, "error": f"{type(exc).__name__}: {exc}"}


def apply_families(results: list[dict[str, Any]], families: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate all families atomically before modifying any member result."""
    by_id = {item.get("analysis_id"): item for item in results}
    pending = []
    seen_family_ids, seen_members = set(), set()
    for family in families:
        family_id = family.get("id")
        method = str(family.get("method", "holm")).lower()
        members = family.get("members", [])
        if method not in {"holm", "bh"}:
            raise ValueError(f"Unsupported multiplicity method: {method}")
        if not family_id or family_id in seen_family_ids:
            raise ValueError(f"Family IDs must be nonempty and unique: {family_id}")
        if not isinstance(members, list) or not members or len(set(members)) != len(members):
            raise ValueError(f"Family {family_id} needs unique, nonempty members")
        overlap = seen_members.intersection(members)
        if overlap:
            raise ValueError(f"Analyses cannot belong to multiple top-level families: {sorted(overlap)}")
        missing = [aid for aid in members if aid not in by_id]
        if missing:
            raise ValueError(f"Family {family_id} refers to absent analyses: {missing}")
        nonprimary = [aid for aid in members if by_id[aid].get("role", "primary") != "primary"]
        if nonprimary:
            raise ValueError(f"Top-level family {family_id} includes non-primary analyses: {nonprimary}")
        p_values = [by_id[aid].get("test", {}).get("p_value") for aid in members]
        if any(p is None or not math.isfinite(float(p)) or not 0 <= float(p) <= 1 for p in p_values):
            raise ValueError(f"Family {family_id} cannot be completed: every registered member needs a finite raw p-value; no smaller denominator is substituted")
        adjusted = core.holm_adjust(p_values) if method == "holm" else core.bh_adjust(p_values)
        pending.append((family_id, method, members, p_values, adjusted))
        seen_family_ids.add(family_id)
        seen_members.update(members)
    records = []
    for family_id, method, members, p_values, adjusted_values in pending:
        for aid, raw_p, adjusted_p in zip(members, p_values, adjusted_values):
            test = by_id[aid].setdefault("test", {})
            test["p_value_adjusted"] = adjusted_p
            test["multiplicity"] = {"family": family_id, "method": method, "m": len(members), "scope": "registered primary analyses only"}
            records.append({"family": family_id, "method": method, "m": len(members), "analysis_id": aid,
                            "p_value": raw_p, "p_value_adjusted": adjusted_p})
    return records


def append_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    if not rows:
        return
    exists = path.exists() and path.stat().st_size > 0
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        if not exists:
            writer.writeheader()
        writer.writerows(rows)


DECISION_TABLE_FIELDS = (
    "analysis_id", "question", "outcome", "outcome_type", "outcome_unit",
    "design", "observation_unit", "unit_id", "group", "group_order",
    "pair_id", "predictor", "predictor_unit", "method", "alternative",
    "alpha", "role", "family",
)


def derive_decision_table(analyses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Project only agent-registered semantics; never infer a study design."""
    derived = []
    for spec in analyses:
        if not isinstance(spec, dict):
            raise ValueError("Every analyses item must be an object")
        clean = core.clean_json(spec)
        item = {name: clean[name] for name in DECISION_TABLE_FIELDS if name in clean}
        for required_semantic in ("question", "design", "observation_unit", "outcome_type"):
            item.setdefault(required_semantic, None)
        derived.append(item)
    return derived


def validate_contract_values(values: Any, path: str = "") -> None:
    """Reject protected computed/status/evidence keys at every nesting level."""
    if isinstance(values, dict):
        for key, value in values.items():
            child = f"{path}.{key}" if path else str(key)
            if normalize_name(key) in PROTECTED_FIELDS:
                raise ValueError(f"Computed/protected field cannot be supplied as a contract patch: {child}")
            validate_contract_values(value, child)
    elif isinstance(values, list):
        for index, value in enumerate(values):
            validate_contract_values(value, f"{path}[{index}]")


def sanitize_contract_values(values: Any) -> Any:
    """Internal API compatibility: discard protected patches, keep canonical payload."""
    if isinstance(values, dict):
        return {key: sanitize_contract_values(value) for key, value in values.items()
                if normalize_name(key) not in PROTECTED_FIELDS}
    if isinstance(values, list):
        return [sanitize_contract_values(value) for value in values]
    return values


def command_run(args: argparse.Namespace) -> int:
    input_root, work_root, output_root = Path(args.input).resolve(), Path(args.work).resolve(), Path(args.output).resolve()
    state_path = work_root / "result-state.json"
    if not state_path.exists():
        inspect_args = argparse.Namespace(input=str(input_root), work=str(work_root), output=str(output_root), language=args.language)
        command_inspect(inspect_args)
    state = read_json(state_path)
    plan = read_json(Path(args.plan).resolve())
    if not isinstance(plan, dict) or not isinstance(plan.get("analyses"), list) or not plan["analyses"]:
        raise ValueError("Plan must contain a nonempty analyses list")
    ids = [item.get("analysis_id") for item in plan["analyses"]]
    if len(set(ids)) != len(ids) or any(not aid for aid in ids):
        raise ValueError("analysis_id values must be nonempty and unique")
    seed = int(plan.get("seed", 20250308))
    max_rows = int(plan.get("max_rows", 10000))
    if not 1 <= max_rows <= 100000:
        raise ValueError("max_rows must be between 1 and 100000")
    for stale in ("inclusion-records.csv", "outlier-records.csv"):
        path = output_root / stale
        if path.exists():
            path.unlink()
    state["results"], state["queries"], state["figures"], state["multiplicity"] = [], [], [], []
    state["workflow_errors"] = []
    if "decision_table" in plan:
        if not isinstance(plan["decision_table"], list):
            raise ValueError("decision_table must be a list when supplied; omit it to derive registered fields from analyses")
        state["decision_table"] = plan["decision_table"]
        state["decision_table_source"] = "explicit_plan"
    else:
        state["decision_table"] = derive_decision_table(plan["analyses"])
        state["decision_table_source"] = "derived_from_analyses_without_semantic_inference"
    state["cleaning_rules"] = []
    state["uncertainty"] = [item for item in state.get("uncertainty", []) if not str(item).startswith("Analysis has not yet run")]
    state["finalized"] = False
    state["language"] = args.language
    failures = 0
    for index, spec in enumerate(plan["analyses"]):
        started = time.monotonic()
        try:
            result, data, records, query, outliers, cleaning = execute_analysis(input_root, spec, max_rows, seed, output_root)
            if query:
                state["queries"].append(query)
            if cleaning:
                state["cleaning_rules"].append(cleaning)
            if records is not None:
                append_csv(output_root / "inclusion-records.csv", records.reset_index(drop=True).to_dict(orient="records"),
                           ["analysis_id", "source_row", "included", "exclusion_reason"])
            append_csv(output_root / "outlier-records.csv", outliers, ["analysis_id", "source_row", "group", "variable", "value", "lower_iqr_fence", "upper_iqr_fence", "action"])
            figure = make_figure(output_root, result, data, records, spec, seed+index)
            if figure:
                state["figures"].append(figure)
                if figure.get("path"):
                    result["figure"] = figure["path"]
                else:
                    result["issues"] = result.get("issues", []) + [f"Figure generation failed: {figure.get('error')}"]
                    if result.get("status") == "success":
                        result["status"] = "needs_review"
        except Exception as exc:
            failures += 1
            result = {"analysis_id": spec.get("analysis_id"), "question": spec.get("question"), "dataset": spec.get("dataset"),
                      "design": spec.get("design"), "outcome": spec.get("outcome"), "unit": spec.get("outcome_unit"),
                      "method": spec.get("method"), "status": "failed", "error": f"{type(exc).__name__}: {exc}",
                      "issues": [f"{type(exc).__name__}: {exc}"], "test": {"statistic": None, "p_value": None, "alpha": spec.get("alpha", 0.05)},
                      "traceback_saved": f"work/error-{spec.get('analysis_id', index)}.txt"}
            write_text(work_root / f"error-{spec.get('analysis_id', index)}.txt", traceback.format_exc())
        result["interpretation"] = generate_interpretation(result, args.language)
        result["elapsed_seconds"] = time.monotonic()-started
        state["results"].append(result)
        for issue in result.get("issues", []):
            entry = f"{result.get('analysis_id')}: {issue}"
            if entry not in state["uncertainty"]:
                state["uncertainty"].append(entry)
        state["change_records"].append({"time": utc_now(), "action": "analysis", "analysis_id": result.get("analysis_id"), "status": result.get("status")})
        # Save valuable results after every analysis, not only at the end.
        projected = project_result(input_root, work_root, output_root, state, args.language)
        write_json(output_root / "analysis-results.json", state["results"])
        write_report(output_root, projected, state.get("narrative", {}), args.language)
    try:
        state["multiplicity"] = apply_families(state["results"], plan.get("families", []))
    except Exception as exc:
        failures += 1
        error_detail = f"Multiplicity adjustment failed: {type(exc).__name__}: {exc}"
        state["workflow_errors"].append(error_detail)
        state["uncertainty"].append(error_detail)
    # Family adjustment can change the interpretation; regenerate it once from the single numeric source.
    for result in state["results"]:
        result["interpretation"] = generate_interpretation(result, args.language)
    save_reproducibility(work_root, output_root, input_root, plan, seed, state=state)
    state = read_json(work_root / "result-state.json")
    state["plan_sha256"] = hashlib.sha256(json.dumps(core.clean_json(plan), sort_keys=True).encode("utf-8")).hexdigest()
    state["seed"] = seed
    if state.get("queries"):
        sql_text = "\n\n".join(f"-- analysis source: {q['dataset']}\n-- row limit: {q['row_limit']}; parameters in query-parameters.json\n{q['sql']};" for q in state["queries"]) + "\n"
        write_text(output_root / "queries.sql", sql_text)
        write_json(output_root / "query-parameters.json", [{"dataset": q["dataset"], "parameters": q["parameters"], "truncated": q["truncated"], "empty_result": q["empty_result"]} for q in state["queries"]])
    write_json(output_root / "analysis-results.json", state["results"])
    projected = project_result(input_root, work_root, output_root, state, args.language)
    write_report(output_root, projected, state.get("narrative", {}), args.language)
    print(json.dumps({"status": projected.get("status", state.get("contract_status")), "analyses": [{"analysis_id": item.get("analysis_id"), "status": item.get("status"), "method": item.get("method"), "estimate": primary_estimate(item), "p_value": item.get("test", {}).get("p_value"), "p_value_adjusted": item.get("test", {}).get("p_value_adjusted")} for item in state["results"]], "failures": failures, "result": str(output_root / "result.json")}, ensure_ascii=False))
    return 1 if failures else 0


def command_finalize(args: argparse.Namespace) -> int:
    input_root, work_root, output_root = Path(args.input).resolve(), Path(args.work).resolve(), Path(args.output).resolve()
    state = read_json(work_root / "result-state.json")
    if args.narrative:
        narrative = read_json(Path(args.narrative).resolve())
        if not isinstance(narrative, dict):
            raise ValueError("narrative must be a JSON object")
        state["narrative"] = narrative
    if args.contract_values:
        values = read_json(Path(args.contract_values).resolve())
        if not isinstance(values, dict):
            raise ValueError("contract-values must be a JSON object")
        validate_contract_values(values)
        state["contract_values"] = values
    if args.narrative:
        shutil.copy2(Path(args.narrative).resolve(), output_root / "narrative.json")
    if args.contract_values:
        shutil.copy2(Path(args.contract_values).resolve(), output_root / "contract-values.json")
    write_reproduce_script(output_root, args.language, bool(args.narrative), bool(args.contract_values))
    state["finalized"] = True
    state["change_records"].append({"time": utc_now(), "action": "finalize", "detail": "Narrative/contract values merged; numeric fields remain script-generated"})
    # Reprojection needs output_root available before artifact inventory.
    state["output_root"] = str(output_root)
    result = project_result(input_root, work_root, output_root, state, args.language)
    write_report(output_root, result, state.get("narrative", {}), args.language)
    # Reproject once so report.md itself appears in the artifact inventory.
    result = project_result(input_root, work_root, output_root, state, args.language)
    final_diagnostics = read_json(work_root / "contract-validation.json", {})
    final_status = result.get("status", final_diagnostics.get("status", "needs_review"))
    print(json.dumps({"status": final_status, "analyses": len(state.get("results", [])), "contract_missing_fields": final_diagnostics.get("contract_missing_fields", []), "result": str(output_root / "result.json")}, ensure_ascii=False))
    return 0 if final_status != "failed" else 1


def command_analyze(args: argparse.Namespace) -> int:
    """Run the four existing stages without weakening their failure codes."""
    common = {"input": args.input, "work": args.work, "output": args.output, "language": args.language}
    inspect_code = command_inspect(argparse.Namespace(**common))
    if inspect_code:
        return inspect_code
    run_code = command_run(argparse.Namespace(**common, plan=args.plan))
    # A completed run with per-analysis failures still has honest state worth
    # finalizing and auditing. Plan-level exceptions propagate to main instead.
    finalize_code = command_finalize(argparse.Namespace(
        **common, narrative=args.narrative, contract_values=args.contract_values,
    ))
    validate_code = command_validate(argparse.Namespace(input=args.input, output=args.output))
    result_code = max(inspect_code, run_code, finalize_code, validate_code)
    print(json.dumps({"entry": "analyze", "stage_exit_codes": {
        "inspect": inspect_code, "run": run_code, "finalize": finalize_code, "validate": validate_code,
    }, "exit_code": result_code}, ensure_ascii=False))
    return result_code


def nonfinite_json_paths(value: Any, path: str = "result") -> list[str]:
    paths = []
    if isinstance(value, dict):
        for key, item in value.items():
            paths.extend(nonfinite_json_paths(item, f"{path}.{key}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            paths.extend(nonfinite_json_paths(item, f"{path}[{index}]"))
    elif isinstance(value, float) and not math.isfinite(value):
        paths.append(path)
    return paths


def affirmative_interpretation_errors(text: Any, path: str) -> list[str]:
    """Target strong affirmative equivalence/causal claims, not cautious negations."""
    if not isinstance(text, str) or not text:
        return []
    errors = []
    sentences = [part.strip() for part in re.split(r"(?<=[.!?。！？])\s+|\n+", text) if part.strip()]
    for sentence in sentences:
        lower = sentence.lower()
        negated = any(token in lower for token in ("not ", "no ", "never", "cannot", "doesn't", "don't")) or any(token in sentence for token in ("不", "未", "不能", "无法", "并非"))
        equivalence = bool(re.search(r"(?i)\b(?:prove[sn]?|demonstrate[sn]?|establish(?:es|ed)?)\s+(?:\w+\s+){0,3}(?:equivalence|equality)\b", sentence)
                           or re.search(r"(?i)\b(?:are|is|were)\s+(?:\w+\s+){0,2}equivalent\b", sentence)
                           or re.search(r"证明.{0,16}(?:相等|等效|无差异)", sentence)
                           or re.search(r"(?:不显著|未检出).{0,24}(?:相等|等效)", sentence))
        causal = bool(re.search(r"(?i)\b(?:causes?|caused)\b|\bcausal effect (?:is|was) (?:established|proven)\b|\bproves? causation\b", sentence)
                      or re.search(r"证明.{0,12}因果|导致", sentence))
        if equivalence and not negated:
            errors.append(f"{path}: non-significance/association is stated as equivalence or equality")
        if causal and not negated:
            errors.append(f"{path}: affirmative causal wording requires evidence beyond this statistical association")
    return errors


def audit_result(input_root: Path, output_root: Path) -> dict[str, Any]:
    errors, warnings = [], []
    result = read_json(output_root / "result.json")
    for path in nonfinite_json_paths(result):
        errors.append(f"Non-finite numeric leaf is not valid scientific JSON: {path}")
    errors.extend(affirmative_interpretation_errors(result.get("task_response", result.get("summary")), "task_response"))
    case, case_error = load_case(input_root)
    if case_error:
        errors.append(case_error)
    contract = case.get("output_contract", {}) if case else {}
    closed = isinstance(contract, dict) and contract.get("additionalProperties") is False
    properties = declared_contract_properties(contract)
    for key in ("case_id", "status", "sources", "uncertainty", "change_records", "analyses"):
        if key in result:
            continue
        # case_id/status remain task-level requirements. Other standard fields
        # may be intentionally excluded only by an explicit closed contract.
        if closed and key not in {"case_id", "status"} and key not in properties:
            continue
        errors.append(f"Missing mandatory field: {key}")
    if "case_id" in result and result.get("case_id") != case_identifier(case):
        errors.append("case_id differs from case.json")
    stored_analyses = read_json(output_root / "analysis-results.json", MISSING)
    if isinstance(result.get("analyses"), list):
        # Open results expose the full array; audit that exact written array so
        # tampering cannot hide behind an unchanged sidecar artifact.
        analyses = result["analyses"]
    elif isinstance(stored_analyses, list):
        # Closed contracts may omit or recursively trim analyses by design.
        analyses = stored_analyses
    else:
        analyses = result.get("analysis_results", [])
        if not isinstance(analyses, list):
            analyses = []
    def projection_differences(actual: Any, reference: Any, path: str) -> list[str]:
        if isinstance(actual, dict) and isinstance(reference, dict):
            differences = []
            for name, value in actual.items():
                child_path = f"{path}.{name}"
                if name not in reference:
                    differences.append(f"{child_path} is absent from analysis-results.json")
                else:
                    differences.extend(projection_differences(value, reference[name], child_path))
            return differences
        if isinstance(actual, list) and isinstance(reference, list):
            differences = []
            if len(actual) != len(reference):
                differences.append(f"{path} length differs from analysis-results.json")
            for index, (value, source) in enumerate(zip(actual, reference)):
                differences.extend(projection_differences(value, source, f"{path}[{index}]"))
            return differences
        if type(actual) is not type(reference) or actual != reference:
            return [f"{path} differs from analysis-results.json"]
        return []

    if closed and isinstance(stored_analyses, list):
        if isinstance(result.get("analyses"), list):
            errors.extend(projection_differences(result["analyses"], stored_analyses, "analyses"))
        elif isinstance(result.get("analysis_results"), list):
            # Closed schemas may expose a recursively projected subtree. Every
            # retained field must still equal the script-owned complete artifact.
            errors.extend(projection_differences(result["analysis_results"], stored_analyses, "analysis_results"))
    statuses = [item.get("status") for item in analyses]
    if result.get("status") == "complete" and (not statuses or any(status != "success" for status in statuses)):
        errors.append("Top-level complete is inconsistent with non-success/missing analyses")
    if result.get("status") == "complete" and (result.get("workflow_errors") or result.get("contract_validation_errors") or any(primary_ci_missing(item) or nested_inference_issue(item) for item in analyses)):
        errors.append("Top-level complete is inconsistent with workflow/contract errors or unavailable required CI")
    if "analysis_results" in result and "analyses" in result and result.get("analysis_results") != result.get("analyses"):
        errors.append("analysis_results alias differs from the script-owned analyses array")
    for item in analyses:
        aid = item.get("analysis_id")
        errors.extend(affirmative_interpretation_errors(item.get("interpretation"), f"{aid}.interpretation"))
        if primary_ci_missing(item):
            errors.append(f"{aid}: success declared despite unavailable required primary CI")
        counts = item.get("counts", {})
        if "raw_rows" in counts and "included_rows" in counts and "excluded_rows" in counts:
            if counts["raw_rows"] != counts["included_rows"] + counts["excluded_rows"]:
                errors.append(f"{aid}: raw/included/excluded counts do not reconcile")
        estimates = item.get("estimates") or []
        if estimates:
            estimate = estimates[0]
            if estimate.get("name") in {"mean_difference", "mean_paired_difference", "mean_difference_from_null"}:
                value = core.finite(estimate.get("value"))
                if value is not None and estimate.get("comparison_mean") is not None and estimate.get("reference_mean") is not None:
                    expected = float(estimate["comparison_mean"])-float(estimate["reference_mean"])
                    if not math.isclose(value, expected, rel_tol=1e-9, abs_tol=1e-9):
                        errors.append(f"{aid}: estimate direction/value is inconsistent with group means")
                interval = estimate.get("ci", {})
                se, df = core.finite(estimate.get("se")), core.finite(estimate.get("df"))
                if value is not None and se is not None and df is not None and interval.get("type") == "two_sided" and interval.get("low") is not None:
                    alpha = float(item.get("test", {}).get("alpha", item.get("alpha", 0.05)))
                    critical = float(core.stats.t.ppf(1-alpha/2, df))
                    expected_low, expected_high = value-critical*se, value+critical*se
                    if not math.isclose(interval["low"], expected_low, rel_tol=1e-7, abs_tol=1e-7) or not math.isclose(interval["high"], expected_high, rel_tol=1e-7, abs_tol=1e-7):
                        errors.append(f"{aid}: CI is not bound to its point estimate/SE/df")
                if len(estimates) > 1 and estimates[1].get("name") in {"hedges_g", "cohen_dz"}:
                    effect = core.finite(estimates[1].get("value"))
                    if value is not None and effect is not None and value*effect < 0:
                        errors.append(f"{aid}: standardized effect direction opposes the raw estimate")
        test = item.get("test", {})
        if test.get("p_value_adjusted") is not None and not 0 <= test["p_value_adjusted"] <= 1:
            errors.append(f"{aid}: adjusted p-value outside [0,1]")
        if item.get("status") == "empty_result":
            interpretation = item.get("interpretation", "")
            affirmative_no_effect = re.search(r"(?i)(there (?:was|is) no effect|no effect was (?:found|observed)|prov(?:e|es|ed) no (?:effect|difference)|no significant difference)", interpretation)
            if affirmative_no_effect or re.search(r"证明.{0,12}无(?:效应|差异)", interpretation):
                errors.append(f"{aid}: empty query interpreted as no effect")
        family_failed = bool((item.get("multiplicity") or {}).get("error"))
        if family_failed and item.get("status") == "success":
            errors.append(f"{aid}: failed pairwise family is hidden under parent success")
        for comparison in item.get("comparisons", []):
            nested = comparison.get("result", {})
            comparison_test = nested.get("test", {})
            nested_estimates = nested.get("estimates") or []
            if nested_estimates:
                nested_estimate = nested_estimates[0]
                if nested_estimate.get("name") == "mean_difference":
                    nested_value = core.finite(nested_estimate.get("value"))
                    comparison_mean = core.finite(nested_estimate.get("comparison_mean"))
                    reference_mean = core.finite(nested_estimate.get("reference_mean"))
                    if nested_value is not None and comparison_mean is not None and reference_mean is not None:
                        if not math.isclose(nested_value, comparison_mean-reference_mean, rel_tol=1e-9, abs_tol=1e-9):
                            errors.append(f"{aid}: pairwise estimate is bound to the wrong group means/direction")
                    nested_groups = nested.get("groups") or []
                    if len(nested_groups) >= 2 and comparison_mean is not None and reference_mean is not None:
                        if not math.isclose(comparison_mean, float(nested_groups[0]["mean"]), rel_tol=1e-9, abs_tol=1e-9) or not math.isclose(reference_mean, float(nested_groups[1]["mean"]), rel_tol=1e-9, abs_tol=1e-9):
                            errors.append(f"{aid}: pairwise group labels and estimate means are inconsistent")
                    if len(nested_estimates) > 1 and nested_estimates[1].get("name") == "hedges_g":
                        nested_g = core.finite(nested_estimates[1].get("value"))
                        if nested_value is not None and nested_g is not None and nested_value*nested_g < 0:
                            errors.append(f"{aid}: pairwise standardized effect direction opposes the raw estimate")
            if not family_failed and comparison_test.get("p_value") is not None and comparison_test.get("p_value_adjusted") is None:
                errors.append(f"{aid}: pairwise comparison lacks registered multiplicity adjustment")
            if family_failed and comparison_test.get("p_value_adjusted") is not None:
                errors.append(f"{aid}: failed pairwise family still has adjusted p-values")
            if item.get("status") == "success" and (nested.get("status") != "success" or comparison_test.get("p_value") is None):
                errors.append(f"{aid}: failed nested inference is hidden under parent success")
        if test.get("multiplicity") and (not closed or "multiplicity" in result) and not any(entry.get("analysis_id") == aid for entry in result.get("multiplicity", [])):
            errors.append(f"{aid}: test declares a multiplicity family but has no family record")
    # The saved plan is an independent registration source: losing every
    # adjusted-p marker must not hide a required family behind complete status.
    saved_plan = read_json(output_root / "analysis-plan.json", {})
    for family in saved_plan.get("families", []) if isinstance(saved_plan, dict) else []:
        family_id = family.get("id")
        for aid in family.get("members", []):
            owner = next((entry for entry in analyses if entry.get("analysis_id") == aid), None)
            if owner is None:
                errors.append(f"Registered family {family_id} refers to absent analysis {aid}")
                continue
            if owner.get("test", {}).get("p_value_adjusted") is None:
                errors.append(f"{aid}: registered family {family_id} has no persisted adjusted p-value")
            if not any(entry.get("family") == family_id and entry.get("analysis_id") == aid for entry in result.get("multiplicity", [])):
                errors.append(f"{aid}: registered family {family_id} has no persisted multiplicity record")
    # Recompute registered family adjustments from the stored independent member list.
    for family in sorted({entry.get("family") for entry in result.get("multiplicity", [])}):
        entries = [entry for entry in result.get("multiplicity", []) if entry.get("family") == family]
        if not entries:
            continue
        method = entries[0].get("method")
        expected = core.holm_adjust([entry.get("p_value") for entry in entries]) if method == "holm" else core.bh_adjust([entry.get("p_value") for entry in entries])
        for entry, adjusted in zip(entries, expected):
            if adjusted is None and entry.get("p_value_adjusted") is None:
                continue
            if adjusted is None or entry.get("p_value_adjusted") is None or not math.isclose(adjusted, entry["p_value_adjusted"], rel_tol=1e-9, abs_tol=1e-12):
                errors.append(f"Multiplicity mismatch in family {family} for {entry.get('analysis_id')}")
    # Revalidate the actual schema rather than trusting a previously written status.
    if contract:
        errors.extend(contract_schema_issues(contract, result))
    report_path = output_root / "report.md"
    if report_path.is_file():
        errors.extend(affirmative_interpretation_errors(report_path.read_text(encoding="utf-8"), "report.md"))
    for filename in ("analysis-results.json", "report.md", "environment.json"): 
        if not (output_root / filename).is_file():
            errors.append(f"Required runtime artifact absent: {filename}")
    if result.get("contract_missing_fields"):
        warnings.append(f"Unresolved contract fields: {result['contract_missing_fields']}")
    return {"valid": not errors, "errors": errors, "warnings": warnings, "analyses": len(statuses), "status": result.get("status")}


def command_validate(args: argparse.Namespace) -> int:
    report = audit_result(Path(args.input).resolve(), Path(args.output).resolve())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["valid"] else 1


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    subparsers = result.add_subparsers(dest="command", required=True)
    def common(subparser: argparse.ArgumentParser, work: bool = True, language: bool = True) -> None:
        subparser.add_argument("--input", required=True, help="Actual case input directory")
        if work:
            subparser.add_argument("--work", required=True, help="Intermediate/private work directory")
        subparser.add_argument("--output", required=True, help="Formal runtime output directory")
        if language:
            subparser.add_argument("--language", choices=["zh", "en"], default="zh")
    analyze_parser = subparsers.add_parser("analyze", help="Single entry: inspect, run, finalize and validate an explicit plan")
    common(analyze_parser)
    analyze_parser.add_argument("--plan", required=True, help="JSON analysis plan; scientific semantics remain Agent-supplied")
    analyze_parser.add_argument("--narrative", help="Optional contextual narrative JSON; computed fields remain protected")
    analyze_parser.add_argument("--contract-values", help="Optional task-specific non-computed contract values JSON")
    analyze_parser.set_defaults(func=command_analyze)
    inspect_parser = subparsers.add_parser("inspect", help="Discover/profile inputs and save a contract-complete partial")
    common(inspect_parser)
    inspect_parser.set_defaults(func=command_inspect)
    run_parser = subparsers.add_parser("run", help="Execute an explicit design/analysis plan")
    common(run_parser)
    run_parser.add_argument("--plan", required=True, help="JSON analysis plan; no dataset-name heuristics")
    run_parser.set_defaults(func=command_run)
    finalize_parser = subparsers.add_parser("finalize", help="Project narrative and task-specific values into the actual output contract")
    common(finalize_parser)
    finalize_parser.add_argument("--narrative", help="Optional contextual narrative JSON; do not hand-copy statistical numbers")
    finalize_parser.add_argument("--contract-values", help="Optional task-specific non-computed contract values JSON")
    finalize_parser.set_defaults(func=command_finalize)
    validate_parser = subparsers.add_parser("validate", help="Audit status, contract paths, count/CI/effect binding and multiplicity")
    common(validate_parser, work=False, language=False)
    validate_parser.set_defaults(func=command_validate)
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
