#!/usr/bin/env python3
"""Rule-led, reversible cleaning for published aggregate-table transcriptions.

No imputation, population inference, filename-based scientific answers, or automatic
statistical-outlier deletion is implemented. All deterministic outputs have one writer.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import platform
import re
import subprocess
import sys
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any

from common import (
    MISSING_CATEGORIES, atomic_json, atomic_text, compact_id, conversion_for,
    decimal_text, exact_affine, json_dumps, json_loads, load_json, load_structured,
    normalize_category, normalize_unit, parse_decimal, safe_relative, schema_types,
    sha256_bytes, sha256_file, validate_json_schema,
)
from table_io import TableReadError, read_table

RESERVED_CONTRACT_FIELDS = {
    "case_id", "status", "sources", "uncertainty", "change_records",
    "cleaned_records", "cleaned_data", "records", "rows", "quality_report",
    "artifacts", "excluded_records", "duplicate_groups", "rules", "rule_table",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def deep_merge(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(left)
    for key, value in right.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def merge_agent_rules(base: dict[str, Any], overlay: dict[str, Any], path: str = "") -> tuple[dict[str, Any], list[str]]:
    """Fill absent rules only; existing dictionary/workorder clauses have priority."""
    result = deepcopy(base)
    conflicts: list[str] = []
    for key, value in overlay.items():
        location = f"{path}/{key}"
        if key not in result:
            result[key] = deepcopy(value)
        elif isinstance(result[key], dict) and isinstance(value, dict):
            result[key], nested = merge_agent_rules(result[key], value, location)
            conflicts.extend(nested)
        elif result[key] != value:
            conflicts.append(location)
    return result, conflicts


def unwrap_config(value: Any) -> dict[str, Any]:
    """Unwrap documented/nested rule envelopes without discarding sibling clauses."""
    if not isinstance(value, dict):
        return {}
    result = deepcopy(value)
    for key in ("data_dictionary", "dictionary", "cleaning_workorder", "workorder", "rules"):
        if isinstance(result.get(key), dict):
            result = deep_merge(unwrap_config(result[key]), result)
    return result


def output_contract_parts(contract: Any) -> tuple[dict[str, dict[str, Any]], list[str], bool, bool]:
    """Normalize properties/direct/fields/list contracts while retaining closure and required."""
    if not isinstance(contract, (dict, list)) or not contract:
        return {}, [], False, False
    item_required: set[str] = set()
    closed = isinstance(contract, dict) and contract.get("additionalProperties") is False
    if isinstance(contract, list):
        raw_properties: Any = contract
    elif isinstance(contract.get("properties"), dict):
        raw_properties = contract["properties"]
    elif "fields" in contract and isinstance(contract.get("fields"), (dict, list)):
        raw_properties = contract["fields"]
    else:
        raw_properties = {key: value for key, value in contract.items()
                          if key not in ("$schema", "type", "required", "additionalProperties", "title", "description")}
    properties: dict[str, dict[str, Any]] = {}
    if isinstance(raw_properties, dict):
        for key, value in raw_properties.items():
            properties[str(key)] = deepcopy(value) if isinstance(value, dict) else {}
    elif isinstance(raw_properties, list):
        for item in raw_properties:
            if isinstance(item, str):
                properties[item] = {}
                continue
            if not isinstance(item, dict):
                continue
            name = item.get("name", item.get("field", item.get("key")))
            if name is None and len(item) == 1:
                name, schema_value = next(iter(item.items()))
                properties[str(name)] = deepcopy(schema_value) if isinstance(schema_value, dict) else {}
                continue
            if name is None:
                continue
            schema_value = deepcopy(item.get("schema", {})) if isinstance(item.get("schema", {}), dict) else {}
            for key, value in item.items():
                if key not in ("name", "field", "key", "schema", "required"):
                    schema_value[key] = deepcopy(value)
            properties[str(name)] = schema_value
            if item.get("required") is True:
                item_required.add(str(name))
    required = contract.get("required") if isinstance(contract, dict) else None
    if not isinstance(required, list):
        required = list(properties) if not item_required else [name for name in properties if name in item_required]
    return properties, [str(item) for item in required], closed, "case_id" in properties


def numeric_leaf_paths(value: Any, path: str = "") -> list[str]:
    if isinstance(value, (int, Decimal)) and not isinstance(value, bool):
        return [path]
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            found.extend(numeric_leaf_paths(item, f"{path}/{str(key).replace('~', '~0').replace('/', '~1')}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(numeric_leaf_paths(item, f"{path}/{index}"))
    return found


def value_at_pointer(value: Any, pointer: str) -> Any:
    for token in pointer.lstrip("/").split("/") if pointer.lstrip("/") else []:
        token = token.replace("~1", "/").replace("~0", "~")
        value = value[int(token)] if isinstance(value, list) else value[token]
    return value


def output_relative_path(output: Path, value: Any) -> Path:
    candidate = Path(str(value))
    resolved = candidate.resolve() if candidate.is_absolute() else (output / candidate).resolve()
    root = output.resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError(f"Evidence path escapes output root: {value}")
    return resolved


def normalize_fields(config: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(config)
    normalized: dict[str, Any] = {}
    for container in ("metrics", "columns", "fields"):
        fields = result.get(container, {})
        if isinstance(fields, dict):
            for name, rule in fields.items():
                normalized[str(name)] = deepcopy(rule) if isinstance(rule, dict) else {"description": str(rule)}
        elif isinstance(fields, list):
            for rule in fields:
                if not isinstance(rule, dict):
                    continue
                name = rule.get("name", rule.get("field", rule.get("column", rule.get("metric"))))
                if name is not None:
                    normalized[str(name)] = deepcopy(rule)
    result["fields"] = normalized
    for section in ("qc_rules", "unit_rules"):
        rules = result.get(section, {})
        if isinstance(rules, dict):
            for name, rule in rules.items():
                if isinstance(rule, dict):
                    target = result["fields"].setdefault(str(name), {})
                    if section == "qc_rules":
                        target["qc"] = deep_merge(target.get("qc", {}), rule)
                    else:
                        target.update(deep_merge(rule, target))
    units = result.get("units", {})
    if isinstance(units, dict):
        for name, unit in units.items():
            if isinstance(unit, str):
                result["fields"].setdefault(str(name), {}).setdefault("unit", unit)
    return result


def translate_operations(config: dict[str, Any]) -> dict[str, Any]:
    result = normalize_fields(config)
    operations = result.get("operations", result.get("steps", []))
    if not isinstance(operations, list):
        return result
    for operation in operations:
        if not isinstance(operation, dict):
            continue
        kind = str(operation.get("action", operation.get("type", operation.get("operation", "")))).lower()
        field = operation.get("field", operation.get("column", operation.get("metric")))
        if field is not None:
            name = str(field)
            rule = result["fields"].setdefault(name, {})
            if "unit" in kind or "conversion" in kind:
                for key in ("target_unit", "to_unit", "canonical_unit", "unit", "unit_column", "conversions", "factor", "conversion_factor", "from_unit", "source_unit", "dimension"):
                    if key in operation:
                        target_key = "target_unit" if key in ("to_unit", "canonical_unit") else key
                        rule[target_key] = deepcopy(operation[key])
            elif "date" in kind:
                rule["type"] = "date"
                for key in ("input_formats", "input_format", "output_format"):
                    if key in operation:
                        rule[key] = deepcopy(operation[key])
            elif "missing" in kind or "sentinel" in kind:
                for key in ("missing_tokens", "missing_values", "missing_codes"):
                    if key in operation:
                        rule[key] = deepcopy(operation[key])
            elif "qc" in kind or "range" in kind or "outlier" in kind:
                rule["qc"] = deep_merge(rule.get("qc", {}), operation.get("qc", operation))
        if "dedup" in kind:
            keys = operation.get("primary_key", operation.get("keys", operation.get("key")))
            if keys:
                result["primary_key"] = keys
            result["duplicates"] = deep_merge(result.get("duplicates", {}), operation.get("policy", operation))
    return result


def normalize_missing_map(*sources: Any) -> dict[str, str]:
    result: dict[str, str] = {}
    for source in sources:
        if isinstance(source, dict):
            for token, category in source.items():
                if isinstance(category, dict):
                    category = category.get("category", category.get("meaning", "unclassified_missing"))
                result[str(token)] = normalize_category(category)
        elif isinstance(source, list):
            for item in source:
                if isinstance(item, dict):
                    token = item.get("token", item.get("value", item.get("code")))
                    if token is not None:
                        result[str(token)] = normalize_category(item.get("category", item.get("meaning", "unclassified_missing")))
                elif item is not None:
                    result[str(item)] = "unclassified_missing"
    return result


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def csv_scalar(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json_dumps(value)
    return value


def csv_bytes(headers: list[str], rows: list[dict[str, Any]]) -> str:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=headers, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: csv_scalar(row.get(key)) for key in headers})
    return stream.getvalue()


def jsonl_text(rows: list[dict[str, Any]]) -> str:
    return "".join(json_dumps(row) + "\n" for row in rows)


def parse_rule_cell(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith(("{", "[")):
            try:
                return json_loads(stripped)
            except json.JSONDecodeError:
                pass
    return value


def tabular_rule_config(path: Path, role: str) -> dict[str, Any]:
    tables = read_table(path)
    rows = [row for table in tables for row in table["rows"]]
    if role == "workorder":
        operations = [{key: parse_rule_cell(value) for key, value in row.items() if value not in (None, "")} for row in rows]
        return translate_operations({"operations": operations})
    fields: dict[str, Any] = {}
    for row in rows:
        name = next((row.get(key) for key in ("field", "column", "name", "metric", "variable") if row.get(key) not in (None, "")), None)
        if name is None:
            continue
        rule = fields.setdefault(str(name), {})
        token = row.get("missing_token", row.get("sentinel"))
        if token not in (None, ""):
            category = row.get("missing_category", row.get("category", "unclassified_missing"))
            rule.setdefault("missing_tokens", {})[str(token)] = normalize_category(category)
        for key, raw_value in row.items():
            if key in ("field", "column", "name", "metric", "variable", "missing_token", "sentinel", "missing_category", "category") or raw_value in (None, ""):
                continue
            value = parse_rule_cell(raw_value)
            if key in ("minimum", "maximum", "min", "max", "soft_minimum", "soft_maximum", "soft_min", "soft_max", "action", "out_of_range_action"):
                rule.setdefault("qc", {})[key] = value
            elif isinstance(value, dict) and isinstance(rule.get(key), dict):
                rule[key] = deep_merge(rule[key], value)
            else:
                rule[key] = value
    return normalize_fields({"fields": fields})


class Engine:
    def __init__(self, input_root: Path, work: Path, output: Path):
        self.input_root = input_root.resolve()
        self.work = work.resolve()
        self.output = output.resolve()
        self.work.mkdir(parents=True, exist_ok=True)
        self.output.mkdir(parents=True, exist_ok=True)
        self.started = utc_now()
        self.issues: list[dict[str, Any]] = []
        self.warnings: list[dict[str, Any]] = []
        self.raw_records: list[dict[str, Any]] = []
        self.audits: list[dict[str, Any]] = []
        self.changes: list[dict[str, Any]] = []
        self.missingness: list[dict[str, Any]] = []
        self.duplicate_groups: list[dict[str, Any]] = []
        self.final_rows: list[dict[str, Any]] = []
        self.excluded_rows: list[dict[str, Any]] = []
        self.headers: list[str] = []
        self.manifest: list[dict[str, Any]] = []
        self.table_manifest: list[dict[str, Any]] = []
        self.config: dict[str, Any] = {}
        self.rule_sources: list[dict[str, Any]] = []
        self.rule_documents: list[dict[str, Any]] = []
        self.case: dict[str, Any] = {}
        self.case_id: Any = None
        self.fatal = False
        self.closed_case_id_conflict = False
        self.overrides: dict[str, Any] = {}
        self.override_evidence: dict[str, Any] = {}
        self.markdown_rule_files: list[dict[str, Any]] = []
        self.agent_rules_valid = False
        self.preflight_failed = False
        self.preflight_written = False
        self._missing_policy_keys: set[tuple[str, str, str]] = set()
        self._load_case_and_manifest()

    def issue(self, category: str, message: str, **details: Any) -> None:
        issue = {"issue_id": f"ISS{len(self.issues) + 1:04d}", "category": category,
                 "message": message, "resolved": False, **details}
        self.issues.append(issue)

    def _load_case_and_manifest(self) -> None:
        if not self.input_root.is_dir():
            self.fatal = True
            self.issue("material_missing", f"Input directory does not exist: {self.input_root}")
            return
        paths = sorted(path for path in self.input_root.rglob("*") if path.is_file() and not path.is_symlink())
        for path in paths:
            try:
                self.manifest.append({"path": path.relative_to(self.input_root).as_posix(),
                                      "absolute_path": str(path), "bytes": path.stat().st_size,
                                      "sha256": sha256_file(path), "role": self.classify(path)})
            except OSError as exc:
                self.issue("tool_failure", f"Cannot hash input {path.name}: {exc}")
        case_path = self.input_root / "case.json"
        try:
            value = load_json(case_path)
            if not isinstance(value, dict):
                raise ValueError("case.json root must be an object")
            self.case = value
            self.case_id = value.get("case_id", value.get("id"))
            if self.case_id is None:
                self.issue("rule_unresolved", "case.json has no case_id/id")
        except Exception as exc:
            self.fatal = True
            self.issue("material_corrupt" if case_path.exists() else "material_missing", f"Cannot read /input/case.json: {exc}")
        if not (self.input_root / "task.md").is_file():
            self.issue("material_missing", "Required /input/task.md is missing")

    def classify(self, path: Path) -> str:
        name = path.name.lower()
        stem = path.stem.lower()
        if path == self.input_root / "case.json":
            return "case"
        if path == self.input_root / "task.md":
            return "task"
        if "workorder" in stem or "work_order" in stem or "cleaning_order" in stem:
            return "workorder"
        if "dictionary" in stem or "data_dict" in stem or stem in ("dict", "schema"):
            return "dictionary"
        if path.suffix.lower() == ".json":
            try:
                value = load_json(path)
                if isinstance(value, dict):
                    if any(key in value for key in ("fields", "columns", "metrics", "qc_rules", "unit_rules", "conversions", "missing_tokens")):
                        return "dictionary"
                    if not any(isinstance(value.get(key), list) for key in ("records", "rows", "data")):
                        return "supporting_material"
            except Exception:
                pass  # the table reader will report malformed declared/table candidates
        if path.suffix.lower() in (".csv", ".tsv", ".txt", ".json", ".jsonl", ".xlsx"):
            return "table_candidate"
        return "supporting_material"

    def input_fingerprint(self) -> str:
        content = [{"path": item["path"], "bytes": item["bytes"], "sha256": item["sha256"]} for item in self.manifest]
        return sha256_bytes(json.dumps(content, sort_keys=True, separators=(",", ":")).encode("utf-8"))

    def contract_parts(self) -> tuple[dict[str, dict[str, Any]], list[str], bool]:
        self.closed_case_id_conflict = False
        contract = self.case.get("output_contract", {})
        if not isinstance(contract, (dict, list)) or not contract:
            names = ["case_id", "status", "cleaned_records", "quality_report", "sources", "uncertainty", "change_records", "artifacts"]
            return {name: {} for name in names}, names, False
        properties, required, closed, case_id_declared = output_contract_parts(contract)
        if not case_id_declared:
            self.closed_case_id_conflict = closed
            properties = {"case_id": {}, **properties}
            required = ["case_id", *[item for item in required if item != "case_id"]]
        return properties, required, closed

    def uncertainty_values(self) -> list[str]:
        values = [f"{item['category']}: {item['message']}" for item in self.issues if not item.get("resolved")]
        values.extend(f"source_warning: {item.get('warning', str(item))}" for item in self.warnings)
        return list(dict.fromkeys(values))

    def _source_values(self, schema: dict[str, Any]) -> Any:
        items = [{"path": item["path"], "sha256": item["sha256"], "role": item["role"]} for item in self.manifest]
        item_schema = schema.get("items", {}) if isinstance(schema.get("items"), dict) else {}
        if "array" in schema_types(schema) and "string" in schema_types(item_schema):
            return [item["path"] for item in items]
        if "string" in schema_types(schema):
            return "provenance.json"
        return items

    def _change_values(self, schema: dict[str, Any]) -> Any:
        item_schema = schema.get("items", {}) if isinstance(schema.get("items"), dict) else {}
        if "array" in schema_types(schema) and "string" in schema_types(item_schema):
            return [item["change_id"] for item in self.changes]
        if "string" in schema_types(schema):
            return "change_records.jsonl"
        return self.changes

    def _adapt_known(self, key: str, value: Any, schema: dict[str, Any]) -> Any:
        types = schema_types(schema)
        if "string" in types and not isinstance(value, str):
            if key in ("quality_report", "statistics", "summary"):
                return json_dumps(value)
            if key in ("cleaned_records", "cleaned_data", "records", "rows"):
                return "cleaned.csv"
        if "array" in types and isinstance(value, dict):
            return [value]
        if key == "artifacts" and "object" in types and isinstance(value, list):
            return {name: name for name in value}
        return value

    def project_result(self, status: str, overrides: dict[str, Any] | None = None, existing: dict[str, Any] | None = None, validate: bool = True) -> tuple[dict[str, Any], list[str]]:
        properties, required, _closed = self.contract_parts()
        overrides = overrides or {}
        result: dict[str, Any] = {}
        unknown_required: list[str] = []
        artifact_names = ["cleaned.csv", "excluded_records.csv", "raw_records.jsonl", "audit_records.jsonl",
                          "change_records.jsonl", "missingness.csv", "duplicate_review.json", "quality_report.json",
                          "quality_report.md", "resolved_rules.json", "analysis_evidence.json", "rule_preflight.json",
                          "next_action.txt", "provenance.json", "independent_verification.json"]
        for path in (sorted(self.output.iterdir()) if self.output.is_dir() else []):
            if path.is_file() and path.suffix.lower() in (".docx", ".pptx", ".xlsx", ".svg", ".pdf", ".png", ".html", ".py", ".sql") and path.name not in artifact_names:
                artifact_names.append(path.name)
        cleaned_records = [{key: value for key, value in row.items()} for row in self.final_rows]
        quality = getattr(self, "quality", {"status": "not_yet_computed"})
        known: dict[str, Any] = {
            "case_id": self.case_id, "status": status, "sources": self.manifest,
            "uncertainty": self.uncertainty_values(), "change_records": self.changes,
            "cleaned_records": cleaned_records, "cleaned_data": cleaned_records,
            "records": cleaned_records, "rows": cleaned_records, "quality_report": quality,
            "artifacts": artifact_names, "excluded_records": self.excluded_rows,
            "duplicate_groups": self.duplicate_groups, "rules": self.config, "rule_table": self.config,
        }
        for key, schema in properties.items():
            normalized = key.lower()
            if normalized == "sources":
                value = self._source_values(schema)
            elif normalized == "change_records":
                value = self._change_values(schema)
            elif normalized == "uncertainty" and "string" in schema_types(schema):
                value = "\n".join(self.uncertainty_values())
            elif normalized in known:
                value = self._adapt_known(normalized, known[normalized], schema)
            elif key in overrides:
                value = overrides[key]
            elif existing and key in existing:
                value = existing[key]
            else:
                # Schema annotations describe acceptable output; they are not evidence
                # for an uncomputed analysis result. Only an explicit case override
                # or a deterministic source above can populate such a field.
                value = None
            if normalized == "status":
                enum = schema.get("enum")
                if isinstance(enum, list) and status not in enum:
                    choices = {"success": ["completed", "complete", "ok"], "partial": ["partial", "incomplete"], "failed": ["failed", "error"]}
                    value = next((choice for choice in choices[status] if choice in enum), status)
            result[key] = value
            if key in required and value is None:
                unknown_required.append(key)
            if validate:
                for error in validate_json_schema(value, schema, key):
                    self.issue("contract_type_error", f"Contract field {error}", field=key)
        return result, unknown_required

    def write_initial_partial(self) -> None:
        atomic_json(self.output / "provenance.json", {"case_id": self.case_id, "input_root": str(self.input_root),
                    "input_fingerprint": self.input_fingerprint(), "inputs": self.manifest, "status": "initialized"})
        result, _ = self.project_result("partial", validate=False)
        atomic_json(self.output / "result.json", result)

    def discover_rule_files(self, role: str) -> list[Path]:
        return [self.input_root / item["path"] for item in self.manifest if item["role"] == role]

    def write_rule_skeleton(self) -> None:
        """Create a located, non-answer transcription template for Markdown rules."""
        if not self.markdown_rule_files or self.agent_rules_valid:
            return
        first = self.markdown_rule_files[0]
        skeleton = {
            "source_locator": first["source_locator"],
            "additional_source_locators": [item["source_locator"] for item in self.markdown_rule_files[1:20]],
            "rules": {
                "table": None,
                "missing_output": "NA",
                "primary_key": [],
                "duplicates": {"exact": "review", "conflict": "review"},
                "fields": {
                    "REPLACE_WITH_SOURCE_FIELD_NAME": {
                        "type": None,
                        "missing_tokens": {},
                        "unit_column": None,
                        "target_unit": None,
                        "conversions": [],
                        "qc": {},
                    }
                },
            },
            "transcription_instructions": {
                "destination": str(self.work / "agent_rules.json"),
                "required": "Replace placeholders only with source-backed clauses; retain source_locator; delete the placeholder field when no field rule is stated.",
                "not_answers": "Nulls, empty rules and placeholder names are interface markers, not scientific defaults.",
            },
        }
        atomic_json(self.work / "agent_rules.skeleton.json", skeleton)

    def rule_preflight(self) -> None:
        """Bounded preflight with exactly one next action and explicit unbound failures."""
        problems: list[dict[str, Any]] = []
        if self.markdown_rule_files and not self.agent_rules_valid:
            for item in self.markdown_rule_files[:20]:
                problems.append({"kind": "unbound_markdown_rule", "source": item["path"],
                                 "message": "Referenced Markdown rule has no valid agent_rules.json binding"})
        definitions = self.config.get("rule_definitions", self.config.get("definitions", {}))
        bound_names = set(self.config.get("fields", {}))
        if isinstance(definitions, dict):
            bound_names.update(str(key) for key in definitions)
        references: list[Any] = []
        for key in ("rule_ref", "rule_refs"):
            references.extend(as_list(self.config.get(key)))
        operations = self.config.get("operations", self.config.get("steps", []))
        if isinstance(operations, list):
            for operation in operations[:200]:
                if not isinstance(operation, dict):
                    continue
                references.extend(as_list(operation.get("rule_ref", operation.get("$ref"))))
                field = operation.get("field", operation.get("column", operation.get("metric")))
                if field is not None:
                    rule = self.field_rule(self.config, str(field))
                    if not rule:
                        problems.append({"kind": "unbound_operation_field", "field": str(field),
                                         "message": "Operation references a field without any executable rule binding"})
        for reference in references[:200]:
            name = str(reference).split("/")[-1]
            if name and name not in bound_names:
                problems.append({"kind": "unbound_rule_reference", "reference": str(reference),
                                 "message": "Referenced rule is not present in fields/rule_definitions"})
        declared_headers = {header for table in self.table_manifest for header in table.get("headers", [])}
        for key in self.primary_key(self.config):
            if declared_headers and key not in declared_headers:
                problems.append({"kind": "unbound_primary_key", "field": key,
                                 "message": "Declared primary-key field is absent from every selected input table"})
        problems = problems[:100]
        if problems:
            self.preflight_failed = True
            for problem in problems:
                self.issue("rule_unresolved", problem["message"], **{key: value for key, value in problem.items() if key != "message"})
        if problems and self.markdown_rule_files:
            next_action = ("Bind every referenced rule from its actual source; for Markdown use "
                           f"{self.work / 'agent_rules.skeleton.json'} to write {self.work / 'agent_rules.json'}, then rerun run")
        elif problems:
            next_action = ("Bind every referenced rule in its actual JSON rule source or remove the unresolved reference; "
                           f"inspect {self.output / 'rule_preflight.json'} and rerun run")
        elif self.issues:
            next_action = f"Inspect {self.output / 'review_required.json'} and resolve the first source-backed blocker, then rerun run"
        else:
            next_action = f"Read {self.output / 'result.json'} and {self.output / 'independent_verification.json'}; no rule transcription is pending"
        payload = {"status": "failed" if problems or self.fatal else "passed", "problem_count": len(problems),
                   "bounded": True, "problem_limit": 100, "problems": problems,
                   "markdown_sources": self.markdown_rule_files[:20], "next_action": next_action}
        atomic_json(self.output / "rule_preflight.json", payload)
        atomic_text(self.output / "next_action.txt", next_action + "\n")
        self.preflight_written = True

    def load_rules(self) -> None:
        combined: dict[str, Any] = {}
        for role in ("dictionary", "workorder"):
            paths = self.discover_rule_files(role)
            if not paths:
                self.issue("material_missing", f"No {role} file discovered; only unambiguous safe operations were run")
            for path in paths:
                try:
                    if path.suffix.lower() in (".csv", ".tsv", ".xlsx"):
                        config = tabular_rule_config(path, role)
                    elif path.suffix.lower() in (".json", ".yaml", ".yml"):
                        raw_rule_value = load_structured(path)
                        config = translate_operations(unwrap_config(raw_rule_value))
                        self.rule_documents.append({"role": role, "path": path.name, "value": raw_rule_value})
                    else:
                        relative = path.relative_to(self.input_root).as_posix()
                        try:
                            line_count = len(path.read_text(encoding="utf-8-sig").splitlines())
                        except Exception:
                            line_count = 0
                        locator = f"{relative} lines 1-{line_count}" if line_count else relative
                        self.markdown_rule_files.append({"role": role, "path": relative, "source_locator": locator,
                                                         "sha256": sha256_file(path)})
                        continue
                    combined = deep_merge(combined, config)
                    self.rule_sources.append({"role": role, "path": path.name, "sha256": sha256_file(path)})
                except Exception as exc:
                    self.issue("material_corrupt", f"Cannot parse {role} {path.name}: {exc}", source=path.name)
        agent_path = self.work / "agent_rules.json"
        if agent_path.is_file():
            try:
                agent_value = load_json(agent_path)
                if not isinstance(agent_value, dict):
                    raise ValueError("agent_rules.json root must be an object")
                source_locator = agent_value.get("source_locator")
                if not source_locator:
                    raise ValueError("agent_rules.json requires a source_locator; no unlocated scientific mapping was applied")
                agent_config = translate_operations(unwrap_config(agent_value.get("rules", agent_value)))
                self.rule_documents.append({"role": "agent_transcribed_rules", "path": str(agent_path), "value": agent_value})
                combined, conflicts = merge_agent_rules(combined, agent_config)
                for conflict in conflicts:
                    self.issue("rule_conflict", f"Agent-transcribed rule conflicts with existing dictionary/workorder at {conflict}; existing clause retained")
                self.rule_sources.append({"role": "agent_transcribed_rules", "path": str(agent_path),
                                          "sha256": sha256_file(agent_path), "source_locator": source_locator})
                self.agent_rules_valid = True
            except Exception as exc:
                self.issue("rule_unresolved", f"Cannot use agent_rules.json: {exc}")
        self.config = normalize_fields(combined)
        self.write_rule_skeleton()

    def selected_tables(self) -> list[tuple[Path, dict[str, Any]]]:
        explicit: list[tuple[Path, dict[str, Any]]] = []
        table_spec = self.config.get("table")
        tables_spec = self.config.get("tables")
        try:
            if table_spec:
                explicit.append((safe_relative(self.input_root, table_spec), {}))
            if isinstance(tables_spec, list):
                for item in tables_spec:
                    if isinstance(item, str):
                        explicit.append((safe_relative(self.input_root, item), {}))
                    elif isinstance(item, dict) and item.get("path"):
                        explicit.append((safe_relative(self.input_root, item["path"]), item))
            elif isinstance(tables_spec, dict):
                for name, item in tables_spec.items():
                    if isinstance(item, dict) and item.get("path"):
                        explicit.append((safe_relative(self.input_root, item["path"]), item))
                    else:
                        explicit.append((safe_relative(self.input_root, name), item if isinstance(item, dict) else {}))
        except ValueError as exc:
            self.issue("rule_unresolved", str(exc))
        if explicit:
            return explicit
        return [(self.input_root / item["path"], {}) for item in self.manifest if item["role"] == "table_candidate"]

    def table_config(self, options: dict[str, Any]) -> dict[str, Any]:
        config = deepcopy(self.config)
        if isinstance(options.get("dictionary"), dict):
            config = deep_merge(config, translate_operations(options["dictionary"]))
        if isinstance(options.get("rules"), dict):
            config = deep_merge(config, translate_operations(options["rules"]))
        direct = {key: value for key, value in options.items() if key not in ("path", "name", "dictionary", "rules")}
        return normalize_fields(deep_merge(config, direct))

    def read_all_tables(self) -> None:
        selected = self.selected_tables()
        if not selected:
            self.issue("material_missing", "No input table discovered")
            self.fatal = True
            return
        seen_paths: set[Path] = set()
        for table_index, (path, options) in enumerate(selected, start=1):
            if path in seen_paths:
                continue
            seen_paths.add(path)
            if not path.is_file():
                self.issue("material_missing", f"Declared table not found: {path}", source=str(path))
                continue
            try:
                io_options = dict(options)
                for io_key in ("encoding", "delimiter"):
                    if io_key not in io_options and io_key in self.config:
                        io_options[io_key] = self.config[io_key]
                tables = read_table(path, io_options)
            except (TableReadError, OSError, ValueError) as exc:
                self.issue("material_corrupt", f"Cannot read table {path.name}: {exc}", source=path.name)
                continue
            for sheet_index, table in enumerate(tables, start=1):
                table_id = compact_id(str(options.get("name") or table.get("sheet") or path.stem)) or f"T{table_index:02d}"
                if any(item["table_id"] == table_id for item in self.table_manifest):
                    table_id = f"{table_id}_{table_index:02d}{sheet_index:02d}"
                config = self.table_config(options)
                source_has_record_id = "record_id" in table["headers"]
                id_column = "record_id"
                if source_has_record_id:
                    id_column = "_clean_record_id"
                    suffix = 2
                    while id_column in table["headers"] or id_column == "table_id":
                        id_column = "_clean_lineage_id" if suffix == 2 else f"_clean_lineage_id_{suffix}"
                        suffix += 1
                lineage = {"internal_id_column": id_column,
                           "source_record_id_column": "record_id" if source_has_record_id else None,
                           "internal_id_semantics": "generated stable cleaning-row ID: table_id:Rxxxxxx",
                           "source_record_id_semantics": "unmodified source record_id column" if source_has_record_id else None}
                table_info = {"table_id": table_id, "path": path.relative_to(self.input_root).as_posix(),
                              "sha256": sha256_file(path), "encoding": table["encoding"], "delimiter": table["delimiter"],
                              "headers": table["headers"], "row_count": len(table["rows"]),
                              "decode_attempts": table["decode_attempts"], "lineage": lineage, "config": config}
                self.table_manifest.append(table_info)
                for warning in table["warnings"]:
                    self.warnings.append({"table_id": table_id, **warning})
                for local_index, (values, source_row) in enumerate(zip(table["rows"], table["source_lines"]), start=1):
                    record_id = f"{table_id}:R{local_index:06d}"
                    source = {"path": table_info["path"], "sha256": table_info["sha256"],
                              "source_row": source_row, "locator": f"{table_info['path']}#record={source_row}"}
                    if table.get("sheet"):
                        source["sheet"] = table["sheet"]
                    raw = {"table_id": table_id, "record_id": record_id, "source": source, "original_record": deepcopy(values)}
                    self.raw_records.append(raw)
                    audit = {"table_id": table_id, "record_id": record_id, "source": source,
                             "original_record": deepcopy(values), "cleaned_record": deepcopy(values),
                             "row_status": "retained", "exclusion": None, "primary_key": None,
                             "change_ids": [], "qc_flags": []}
                    self.audits.append(audit)
                    self.process_record(audit, config, id_column)
        if not self.table_manifest:
            self.fatal = True

    def field_rule(self, config: dict[str, Any], field: str) -> dict[str, Any]:
        fields = config.get("fields", {})
        if field in fields:
            return fields[field]
        stripped = {str(key).strip(): value for key, value in fields.items()}
        return stripped.get(field.strip(), {})

    @staticmethod
    def pointer_token(value: Any) -> str:
        return str(value).replace("~", "~0").replace("/", "~1")

    def field_rule_locators(self, field: str) -> list[str]:
        found: list[str] = []
        def walk(value: Any, pointer: str, source: str) -> None:
            if isinstance(value, dict):
                for container in ("fields", "columns"):
                    mapping = value.get(container)
                    if isinstance(mapping, dict) and field in mapping:
                        found.append(f"{source}#{pointer}/{container}/{self.pointer_token(field)}")
                for container in ("metrics", "fields", "columns"):
                    sequence = value.get(container)
                    if isinstance(sequence, list):
                        for index, item in enumerate(sequence):
                            if isinstance(item, dict) and field in (item.get("name"), item.get("field"), item.get("column"), item.get("metric")):
                                found.append(f"{source}#{pointer}/{container}/{index}")
                for key, item in value.items():
                    walk(item, f"{pointer}/{self.pointer_token(key)}", source)
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    walk(item, f"{pointer}/{index}", source)
        for document in self.rule_documents:
            walk(document["value"], "", document["path"])
        return list(dict.fromkeys(found))

    def global_rule_locators(self, *keys: str) -> list[str]:
        found: list[str] = []
        def walk(value: Any, pointer: str, source: str) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    next_pointer = f"{pointer}/{self.pointer_token(key)}"
                    if key in keys:
                        found.append(f"{source}#{next_pointer}")
                    walk(item, next_pointer, source)
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    walk(item, f"{pointer}/{index}", source)
        for document in self.rule_documents:
            walk(document["value"], "", document["path"])
        return list(dict.fromkeys(found))

    def add_change(self, audit: dict[str, Any], config: dict[str, Any], field: str, action: str,
                   reason: str, status: str, **details: Any) -> dict[str, Any]:
        change = {"change_id": f"CHG{len(self.changes) + 1:07d}", "table_id": audit["table_id"],
                  "record_id": audit["record_id"], "source": audit["source"], "field": field,
                  "original_value": audit["original_record"].get(field),
                  "normalized_value": audit["cleaned_record"].get(field), "rule": details.pop("rule", "unspecified"),
                  "rule_sources": [item["path"] for item in self.rule_sources],
                  "rule_locator": details.pop("rule_locator", self.field_rule_locators(field)),
                  "action": action,
                  "reason": reason, "status": status, **details}
        self.changes.append(change)
        audit["change_ids"].append(change["change_id"])
        return change

    def missing_token(self, raw: Any, mapping: dict[str, str]) -> str | None:
        if raw is None:
            return "" if "" in mapping else None
        text = str(raw)
        candidates = [text]
        if text.strip() != text:
            candidates.append(text.strip())
        for candidate in candidates:
            if candidate in mapping:
                return candidate
            upper = candidate.upper()
            for token in mapping:
                if token.upper() == upper and token not in ("", "0"):
                    return token
        return None

    def contract_allows_null_field(self, field: str) -> bool:
        """Check every actual embedded-record alias that exposes this column."""
        properties, _, _ = self.contract_parts()
        found_array = False
        for alias in ("cleaned_records", "cleaned_data", "records", "rows"):
            if alias not in properties:
                continue
            schema = properties[alias]
            alias_types = schema_types(schema)
            # _adapt_known emits a path string whenever string is allowed; otherwise
            # an array declaration or an unconstrained schema exposes actual records.
            if "string" in alias_types or (alias_types and "array" not in alias_types):
                continue
            found_array = True
            item_schema = schema.get("items", {})
            if not isinstance(item_schema, dict):
                item_schema = {}
            item_types = schema_types(item_schema)
            if item_types and "object" not in item_types:
                return False
            item_properties = item_schema.get("properties")
            if not isinstance(item_properties, dict):
                continue
            if field not in item_properties:
                if item_schema.get("additionalProperties") is False:
                    return False
                continue
            field_schema = item_properties[field]
            if isinstance(field_schema, dict):
                field_types = schema_types(field_schema)
                if field_types and "null" not in field_types:
                    return False
        return found_array

    def missing_output_policy(self, config: dict[str, Any], field: str) -> tuple[Any, str]:
        raw = config.get("missing_output", config.get("missing_representation", "NA"))
        numeric = False
        if raw is not None and not isinstance(raw, bool):
            try:
                parse_decimal(raw)
                numeric = True
            except (InvalidOperation, ValueError):
                pass
        if raw is not None and not numeric:
            return str(raw), "text"
        key = (str(raw), field, "null" if self.contract_allows_null_field(field) else "reject")
        if key[2] == "null":
            if numeric and key not in self._missing_policy_keys:
                self.warnings.append({"warning": f"Numeric missing_output {raw!r} for {field} is ambiguous with a measured number; explicit JSON null is used instead, with missing_category retained in missingness.csv and change_records.jsonl"})
            self._missing_policy_keys.add(key)
            return None, "null"
        if key not in self._missing_policy_keys:
            self.issue("rule_conflict", f"missing_output {raw!r} for {field} is numeric/ambiguous and the actual record contract cannot represent an explicit null with its missing category; the representation rule is rejected and no zero replacement is emitted", field=field)
        self._missing_policy_keys.add(key)
        return raw, "reject"

    def process_record(self, audit: dict[str, Any], config: dict[str, Any], id_column: str) -> None:
        original = audit["original_record"]
        cleaned = audit["cleaned_record"]
        global_missing = normalize_missing_map(config.get("missing_tokens"), config.get("missing_values"), config.get("missing_codes"))
        for field in list(original):
            rule = self.field_rule(config, field)
            raw = original[field]
            mapping = normalize_missing_map(global_missing, rule.get("missing_tokens"), rule.get("missing_values"), rule.get("missing_codes"))
            token = self.missing_token(raw, mapping)
            if token is not None or (raw is None or (isinstance(raw, str) and not raw.strip())):
                category = mapping.get(token or "", "entry_missing" if raw is None or not str(raw).strip() else "unclassified_missing")
                if category not in MISSING_CATEGORIES:
                    self.issue("rule_unresolved", f"Unknown missing category {category} for {field}", record_id=audit["record_id"], field=field)
                missing_output, missing_mode = self.missing_output_policy(config, field)
                if missing_mode == "reject":
                    cleaned[field] = raw
                    self.add_change(audit, config, field, "flag_missing_representation_conflict",
                        f"Source token {raw!r} has category {category}, but the ambiguous numeric missing representation is contract-incompatible; original retained",
                        "review_required", rule="missing_output_contract_guard", missing_category=category, source_token=raw)
                    continue
                cleaned[field] = missing_output
                change = self.add_change(audit, config, field, "classify_missing",
                    f"Source token {raw!r} classified as {category}; no value imputed", "missing",
                    rule="missing_token_mapping" if token is not None else "blank_cell", missing_category=category,
                    source_token=raw)
                self.missingness.append({"table_id": audit["table_id"], "record_id": audit["record_id"], "field": field,
                    "source_locator": audit["source"]["locator"], "original_value": raw, "normalized_value": missing_output,
                    "category": category, "reason": change["reason"], "change_id": change["change_id"]})
                continue
            if isinstance(raw, str) and raw.strip().upper() in ("ND", "NA", "N/A", "NULL", "NONE", "-999"):
                self.issue("rule_unresolved", f"Potential missing/sentinel token {raw!r} in {field} lacks a dictionary/workorder mapping; original retained",
                           record_id=audit["record_id"], field=field)
                self.add_change(audit, config, field, "flag_unclassified_token", "No source-backed missing semantics; value retained for Agent review",
                                "review_required", rule="conservative_unmapped_token")
                continue
            kind = str(rule.get("type", rule.get("kind", rule.get("data_type", "")))).lower()
            if kind in ("decimal", "numeric", "number", "float", "integer", "int"):
                self.process_numeric(audit, config, field, rule, raw)
            elif kind in ("date", "datetime", "timestamp"):
                self.process_date(audit, config, field, rule, raw)
            else:
                normalize = rule.get("normalize", {}) if isinstance(rule.get("normalize"), dict) else {}
                new = raw
                if isinstance(raw, str) and (rule.get("trim") or normalize.get("trim")):
                    new = raw.strip()
                if isinstance(new, str) and normalize.get("case") in ("lower", "upper"):
                    new = new.lower() if normalize["case"] == "lower" else new.upper()
                text_map = rule.get("text_map", rule.get("encoding_map", {}))
                if isinstance(new, str) and isinstance(text_map, dict) and new in text_map:
                    new = text_map[new]
                if new != raw:
                    cleaned[field] = new
                    self.add_change(audit, config, field, "normalize_text", "Explicit field mapping/normalization", "normalized",
                                    rule="field_text_normalization", mapping={str(raw): new})

    def process_numeric(self, audit: dict[str, Any], config: dict[str, Any], field: str, rule: dict[str, Any], raw: Any) -> None:
        try:
            value = parse_decimal(raw)
        except (InvalidOperation, ValueError) as exc:
            missing_output, missing_mode = self.missing_output_policy(config, field)
            if missing_mode == "reject":
                self.add_change(audit, config, field, "flag_invalid_numeric_representation_conflict",
                    f"Numeric parsing failed ({exc}), but the configured missing representation is ambiguous and contract-incompatible; original retained",
                    "review_required", rule="missing_output_contract_guard", missing_category="invalid_source")
                return
            audit["cleaned_record"][field] = missing_output
            change = self.add_change(audit, config, field, "invalidate_unparseable_numeric",
                f"Numeric parsing failed ({exc}); original retained in audit and no replacement imputed", "invalid_source",
                rule="declared_numeric_type", missing_category="invalid_source")
            self.missingness.append({"table_id": audit["table_id"], "record_id": audit["record_id"], "field": field,
                "source_locator": audit["source"]["locator"], "original_value": raw, "normalized_value": missing_output,
                "category": "invalid_source", "reason": change["reason"], "change_id": change["change_id"]})
            return
        source_unit = rule.get("unit", rule.get("source_unit"))
        unit_column = rule.get("unit_column")
        if unit_column:
            source_unit = audit["original_record"].get(unit_column)
        target_unit = rule.get("target_unit", rule.get("canonical_unit"))
        converted = value
        if target_unit is not None and (source_unit is None or not str(source_unit).strip()):
            self.issue("rule_unresolved", f"Target unit {target_unit} is declared for {field}, but the source unit is absent; original retained",
                       record_id=audit["record_id"], field=field)
            self.add_change(audit, config, field, "flag_unresolved_unit", "No target-unit conversion or decimal rewriting attempted without a source unit",
                            "review_required", rule="unit_source_required", source_unit=source_unit, target_unit=target_unit)
            return
        if target_unit is not None and source_unit is not None:
            conversion = conversion_for(rule, source_unit, target_unit)
            if conversion is None:
                self.issue("rule_unresolved", f"No dimension-checked conversion from {source_unit} to {target_unit} for {field}; original retained",
                           record_id=audit["record_id"], field=field)
                self.add_change(audit, config, field, "flag_unresolved_unit", "Conversion not attempted without compatible dimensions and an exact rule",
                                "review_required", rule="unit_dimension_guard", source_unit=source_unit, target_unit=target_unit)
                return
            converted = exact_affine(value, conversion["factor"], conversion["offset"])
            audit["cleaned_record"][field] = decimal_text(converted)
            formula = f"({decimal_text(value)}) * ({decimal_text(conversion['factor'])}) + ({decimal_text(conversion['offset'])})"
            self.add_change(audit, config, field, "unit_conversion", "Exact decimal conversion after dimension compatibility check",
                "converted", rule=conversion["rule_id"], source_unit=str(source_unit), target_unit=str(target_unit),
                dimension=conversion["dimension"], direction=conversion["direction"], factor=decimal_text(conversion["factor"]),
                offset=decimal_text(conversion["offset"]), formula=formula, basis=conversion["basis"], original_numeric_text=str(raw))
            if unit_column and unit_column in audit["cleaned_record"]:
                audit["cleaned_record"][unit_column] = target_unit
        else:
            audit["cleaned_record"][field] = decimal_text(value)
            if decimal_text(value) != str(raw):
                self.add_change(audit, config, field, "normalize_decimal", "Decimal lexeme normalized without rounding", "normalized",
                                rule="declared_numeric_type", original_numeric_text=str(raw))
        qc = rule.get("qc", {}) if isinstance(rule.get("qc"), dict) else {}
        minimum = qc.get("minimum", qc.get("min", rule.get("minimum")))
        maximum = qc.get("maximum", qc.get("max", rule.get("maximum")))
        valid_range = qc.get("valid_range")
        if isinstance(valid_range, list) and len(valid_range) == 2:
            minimum, maximum = valid_range
        soft_min = qc.get("soft_minimum", qc.get("soft_min"))
        soft_max = qc.get("soft_maximum", qc.get("soft_max"))
        for bound_name, bound, comparison in (("minimum", minimum, lambda x, b: x < b), ("maximum", maximum, lambda x, b: x > b),
                                               ("soft_minimum", soft_min, lambda x, b: x < b), ("soft_maximum", soft_max, lambda x, b: x > b)):
            if bound is None:
                continue
            try:
                bound_decimal = parse_decimal(bound)
            except (InvalidOperation, ValueError):
                self.issue("rule_unresolved", f"Invalid QC {bound_name} for {field}: {bound}", field=field)
                continue
            if comparison(converted, bound_decimal):
                action = str(qc.get("action", qc.get("out_of_range_action", "flag_keep"))).lower()
                soft = bound_name.startswith("soft")
                flag = {"field": field, "bound": bound_name, "bound_value": str(bound), "value": decimal_text(converted),
                        "action": "flag_keep" if soft else action, "rule": "explicit_QC_range"}
                audit["qc_flags"].append(flag)
                if soft or action == "flag_keep":
                    self.add_change(audit, config, field, "qc_flag_keep",
                        f"Converted value violates explicit {bound_name}; retained under the stated flag_keep rule" if not soft else
                        f"Converted value crosses soft {bound_name}; diagnostic candidate retained, never deleted for statistical position alone",
                        "flagged_retained", rule="explicit_QC_range", qc_flag=flag)
                    continue
                if action in ("invalid", "mark_invalid", "invalidate", "invalid_source"):
                    missing_output, missing_mode = self.missing_output_policy(config, field)
                    if missing_mode == "reject":
                        self.add_change(audit, config, field, "qc_review",
                            f"Explicit hard QC {bound_name} declares the value invalid, but the configured numeric missing representation is contract-incompatible; converted value retained for review",
                            "review_required", rule="missing_output_contract_guard", qc_flag=flag, missing_category="invalid_source")
                        break
                    audit["cleaned_record"][field] = missing_output
                    change = self.add_change(audit, config, field, "invalidate_qc",
                        f"Explicit hard QC {bound_name} declares the source value invalid; no replacement imputed", "invalid_source",
                        rule="explicit_QC_range", qc_flag=flag, missing_category="invalid_source")
                    self.missingness.append({"table_id": audit["table_id"], "record_id": audit["record_id"], "field": field,
                        "source_locator": audit["source"]["locator"], "original_value": raw, "normalized_value": missing_output,
                        "category": "invalid_source", "reason": change["reason"], "change_id": change["change_id"]})
                    break
                if action == "exclude":
                    reason = f"Explicit hard QC {bound_name} requires exclusion; source and rule remain in audit"
                    audit["row_status"] = "excluded"
                    audit["exclusion"] = {"group_id": "", "kept_record_id": "", "reason": reason}
                    self.add_change(audit, config, field, "exclude_qc", reason, "excluded", rule="explicit_QC_range", qc_flag=flag)
                    break
                self.add_change(audit, config, field, "qc_review", f"Converted value violates explicit {bound_name}; retained pending review",
                                "review_required", rule="explicit_QC_range", qc_flag=flag)
                self.issue("rule_unresolved", f"QC action {action} requires record-level review; value retained" if action == "review" else f"Unsupported QC action {action}; value retained",
                           record_id=audit["record_id"], field=field)
        if converted == 0:
            audit.setdefault("true_zero_fields", []).append(field)

    def process_date(self, audit: dict[str, Any], config: dict[str, Any], field: str, rule: dict[str, Any], raw: Any) -> None:
        formats = as_list(rule.get("input_formats", rule.get("input_format")))
        output_format = rule.get("output_format")
        if not formats or output_format is None:
            self.issue("rule_unresolved", f"Date field {field} needs explicit input_formats and output_format; original retained",
                       record_id=audit["record_id"], field=field)
            return
        parsed = None
        for format_value in formats:
            try:
                if str(format_value).upper() in ("ISO8601", "ISO-8601"):
                    parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                else:
                    parsed = datetime.strptime(str(raw), str(format_value))
                break
            except ValueError:
                continue
        if parsed is None:
            self.issue("rule_unresolved", f"Date {raw!r} in {field} does not match declared formats; original retained",
                       record_id=audit["record_id"], field=field)
            return
        if str(output_format).upper() in ("ISO8601", "ISO-8601"):
            normalized = parsed.isoformat()
        else:
            normalized = parsed.strftime(str(output_format))
        audit["cleaned_record"][field] = normalized
        if normalized != raw:
            self.add_change(audit, config, field, "date_conversion", "Parsed only with declared input format; no timezone or precision rule added",
                            "converted", rule="declared_date_formats", input_formats=formats, output_format=output_format)

    def primary_key(self, config: dict[str, Any]) -> list[str]:
        duplicates = config.get("duplicates", {}) if isinstance(config.get("duplicates"), dict) else {}
        value = config.get("primary_key", config.get("primaryKey", duplicates.get("keys", duplicates.get("key"))))
        return [str(item) for item in as_list(value) if str(item)]

    def normalized_key_value(self, audit: dict[str, Any], field: str, config: dict[str, Any]) -> str:
        value = audit["cleaned_record"].get(field)
        rule = self.field_rule(config, field)
        text = "" if value is None else str(value)
        normalize = rule.get("normalize", {}) if isinstance(rule.get("normalize"), dict) else {}
        if rule.get("trim") or normalize.get("trim", True):
            text = text.strip()
        if normalize.get("case", "lower") == "lower":
            text = text.casefold()
        return text

    def process_duplicates(self) -> None:
        for table in self.table_manifest:
            table_id, config = table["table_id"], table["config"]
            audits = [item for item in self.audits if item["table_id"] == table_id and item["row_status"] != "excluded"]
            keys = self.primary_key(config)
            if not keys:
                continue
            missing_key_columns = [key for key in keys if any(key not in item["original_record"] for item in audits)]
            if missing_key_columns:
                self.issue("rule_unresolved", f"Primary key columns absent in {table_id}: {missing_key_columns}")
                continue
            groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
            for audit in audits:
                key = tuple(self.normalized_key_value(audit, field, config) for field in keys)
                audit["primary_key"] = {field: audit["cleaned_record"].get(field) for field in keys}
                groups.setdefault(key, []).append(audit)
            duplicates = config.get("duplicates", {}) if isinstance(config.get("duplicates"), dict) else {}
            exact_policy = str(duplicates.get("exact", duplicates.get("exact_duplicates", "review")))
            conflict_policy = str(duplicates.get("conflict", duplicates.get("conflicts", "review")))
            order = duplicates.get("keep_order", duplicates.get("retention_order", []))
            for key, group in sorted(groups.items(), key=lambda item: item[0]):
                if len(group) < 2:
                    continue
                group_id = f"DUP{len(self.duplicate_groups) + 1:05d}"
                missing_semantics = {item["record_id"]: {entry["field"]: entry["category"] for entry in self.missingness if entry["record_id"] == item["record_id"]} for item in group}
                payload = {item["record_id"]: json.dumps({"cleaned": item["cleaned_record"], "missing_semantics": missing_semantics[item["record_id"]]},
                                                          ensure_ascii=False, sort_keys=True, default=str) for item in group}
                exact = len(set(payload.values())) == 1
                uncertain_key_parts = {(item["record_id"], change["field"]) for item in group for change in self.changes
                                       if change["record_id"] == item["record_id"] and change["field"] in keys and
                                       change.get("status") in ("missing", "invalid_source", "review_required")}
                key_valid = not uncertain_key_parts and all(item["original_record"].get(field) is not None and str(item["original_record"].get(field)).strip()
                                                            for item in group for field in keys)
                policy = (exact_policy if exact else conflict_policy) if key_valid else "review"
                record = {"group_id": group_id, "table_id": table_id, "type": "exact_duplicate" if exact else "primary_key_conflict",
                          "primary_key": dict(zip(keys, key)), "record_ids": [item["record_id"] for item in group], "key_valid": key_valid,
                          "missing_semantics": missing_semantics, "policy": policy, "keep_record_id": None, "excluded_record_ids": [], "reason": None}
                if policy in ("keep_first", "keep", "exclude", "keep_ordered"):
                    ordered = self.order_group(group, order)
                    keep = ordered[0]
                    record["keep_record_id"] = keep["record_id"]
                    record["reason"] = f"Explicit {policy} policy; deterministic keep_order={order or ['_source_row:asc']}"
                    for item in ordered[1:]:
                        item["row_status"] = "excluded"
                        item["exclusion"] = {"group_id": group_id, "kept_record_id": keep["record_id"], "reason": record["reason"]}
                        record["excluded_record_ids"].append(item["record_id"])
                        self.add_change(item, config, next(iter(keys)), "exclude_duplicate", record["reason"], "excluded",
                                        rule="primary_key_duplicate_policy", rule_locator=self.global_rule_locators("primary_key", "primaryKey", "duplicates"),
                                        duplicate_group_id=group_id, kept_record_id=keep["record_id"])
                else:
                    decision = self.duplicate_decision(group_id)
                    if decision:
                        self.apply_duplicate_decision(record, group, decision, keys, config)
                    else:
                        if not key_valid:
                            record["reason"] = "Missing/invalid/unresolved primary-key component; records retained and never auto-deduplicated"
                        else:
                            record["reason"] = "Conflicting records retained; no silent majority/mean/name-based merge" if not exact else "Exact duplicate group requires review under the stated policy"
                        self.issue("rule_unresolved", record["reason"], duplicate_group_id=group_id, record_ids=record["record_ids"])
                self.duplicate_groups.append(record)
            self.process_near_duplicates(table_id, config, audits)

    def order_group(self, group: list[dict[str, Any]], order: Any) -> list[dict[str, Any]]:
        specifications = order if isinstance(order, list) else [order]
        parsed = []
        for spec in specifications:
            if isinstance(spec, dict):
                parsed.append((str(spec.get("field", "_source_row")), str(spec.get("order", "asc")).lower()))
            elif spec:
                parts = str(spec).replace(":", " ").split()
                parsed.append((parts[0], parts[1].lower() if len(parts) > 1 else "asc"))
        if not parsed:
            parsed = [("_source_row", "asc")]
        ordered = list(group)
        for field, direction in reversed(parsed):
            def key(audit: dict[str, Any], selected: str = field) -> Any:
                if selected == "_source_row":
                    return int(audit["source"]["source_row"])
                if selected == "_source_path":
                    return audit["source"]["path"]
                value = audit["cleaned_record"].get(selected)
                try:
                    return (0, parse_decimal(value))
                except (InvalidOperation, ValueError):
                    return (1, "" if value is None else str(value))
            try:
                ordered.sort(key=key, reverse=direction in ("desc", "descending"))
            except TypeError as exc:
                self.issue("rule_unresolved", f"Duplicate keep_order {field} is not comparable: {exc}")
        return ordered

    def duplicate_decision(self, group_id: str) -> dict[str, Any] | None:
        path = self.work / "decisions.json"
        if not path.is_file():
            return None
        try:
            decisions = load_json(path)
            for item in as_list(decisions.get("duplicates")):
                if isinstance(item, dict) and item.get("group_id") == group_id:
                    if not item.get("reason") or not item.get("source_locator"):
                        self.issue("rule_unresolved", f"Duplicate decision {group_id} needs reason and source_locator")
                        return None
                    return item
        except Exception as exc:
            self.issue("rule_unresolved", f"Cannot read duplicate decisions: {exc}")
        return None

    def apply_duplicate_decision(self, record: dict[str, Any], group: list[dict[str, Any]], decision: dict[str, Any], keys: list[str], config: dict[str, Any]) -> None:
        action = decision.get("action")
        if not record.get("key_valid", True) and action != "keep_separate":
            self.issue("rule_unresolved", f"Duplicate decision {record['group_id']} cannot exclude records with an invalid/missing key")
            return
        if action == "keep_separate":
            record["policy"] = "agent_keep_separate"
            record["reason"] = decision["reason"]
            record["decision_source"] = decision["source_locator"]
            return
        keep_id = decision.get("keep_record_id")
        if action != "keep" or keep_id not in [item["record_id"] for item in group]:
            self.issue("rule_unresolved", f"Invalid duplicate decision for {record['group_id']}; all records retained")
            return
        record["policy"] = "agent_keep"
        record["keep_record_id"] = keep_id
        record["reason"] = decision["reason"]
        record["decision_source"] = decision["source_locator"]
        for item in group:
            if item["record_id"] == keep_id:
                continue
            item["row_status"] = "excluded"
            item["exclusion"] = {"group_id": record["group_id"], "kept_record_id": keep_id, "reason": decision["reason"]}
            record["excluded_record_ids"].append(item["record_id"])
            self.add_change(item, config, keys[0], "exclude_duplicate_by_decision", decision["reason"], "excluded",
                            rule="agent_record_decision", rule_locator=self.global_rule_locators("primary_key", "primaryKey", "duplicates"),
                            duplicate_group_id=record["group_id"], kept_record_id=keep_id,
                            decision_source=decision["source_locator"])

    def process_near_duplicates(self, table_id: str, config: dict[str, Any], audits: list[dict[str, Any]]) -> None:
        audits = [item for item in audits if item["row_status"] != "excluded"]
        near = config.get("near_duplicates", config.get("near_duplicate", {}))
        if not isinstance(near, dict):
            return
        keys = [str(item) for item in as_list(near.get("keys", near.get("key"))) if str(item)]
        if not keys:
            return
        protected = [str(item) for item in as_list(near.get("protected", near.get("distinct_by"))) if str(item)]
        groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
        for audit in audits:
            key = tuple(self.normalized_key_value(audit, field, config) for field in keys)
            groups.setdefault(key, []).append(audit)
        for key, group in sorted(groups.items(), key=lambda item: item[0]):
            ids = [item["record_id"] for item in group]
            if len(group) < 2 or all(item["row_status"] == "excluded" for item in group):
                continue
            protected_values = {item["record_id"]: {field: item["cleaned_record"].get(field) for field in protected} for item in group}
            distinct = len({json.dumps(value, sort_keys=True, default=str) for value in protected_values.values()}) > 1
            review = {"group_id": f"NEAR{len(self.duplicate_groups) + 1:05d}", "table_id": table_id,
                      "type": "near_duplicate_kept_separate" if distinct else "near_duplicate_candidate",
                      "near_key": dict(zip(keys, key)), "record_ids": ids, "protected_fields": protected_values,
                      "policy": "keep_separate" if distinct else "review", "keep_record_id": None,
                      "excluded_record_ids": [], "reason": "Batch/time/protected semantics differ; name similarity is not identity" if distinct else "Approximate match is a review candidate only"}
            if distinct:
                for item in group:
                    self.add_change(item, config, keys[0], "near_duplicate_keep_separate", review["reason"], "retained",
                                    rule="protected_source_semantics", rule_locator=self.global_rule_locators("near_duplicates", "near_duplicate"),
                                    near_group_id=review["group_id"])
            elif review["type"] == "near_duplicate_candidate":
                self.issue("rule_unresolved", review["reason"], near_group_id=review["group_id"], record_ids=ids)
            self.duplicate_groups.append(review)

    def assemble_outputs(self) -> None:
        all_fields = ["table_id", "record_id"]
        for table in self.table_manifest:
            id_column = table.get("lineage", {}).get("internal_id_column", "record_id")
            if id_column not in all_fields:
                all_fields.append(id_column)
            for field in table["headers"]:
                if field not in all_fields:
                    all_fields.append(field)
        self.headers = all_fields
        table_by_id = {item["table_id"]: item for item in self.table_manifest}
        for audit in self.audits:
            table = table_by_id[audit["table_id"]]
            id_column = table.get("lineage", {}).get("internal_id_column", "record_id")
            row = {"table_id": audit["table_id"], "record_id": audit["record_id"]}
            for field in table["headers"]:
                row[field] = audit["cleaned_record"].get(field)
            if id_column != "record_id":
                row[id_column] = audit["record_id"]
            if audit["row_status"] == "excluded":
                self.excluded_rows.append({**row, "exclusion_reason": audit["exclusion"]["reason"],
                                           "kept_record_id": audit["exclusion"]["kept_record_id"],
                                           "duplicate_group_id": audit["exclusion"]["group_id"]})
            else:
                self.final_rows.append(row)

    def make_quality(self) -> dict[str, Any]:
        retained_ids = {item["record_id"] for item in self.audits if item.get("row_status") != "excluded"}
        retained_missing = [item for item in self.missingness if item["record_id"] in retained_ids]
        field_stats: dict[tuple[str, str], dict[str, Any]] = {}
        for table in self.table_manifest:
            for field in table["headers"]:
                field_stats[(table["table_id"], field)] = {
                    "table_id": table["table_id"], "field": field, "missing_count": 0,
                    "denominator": 0, "missing_rate": None, "categories": {}}
        for row in self.final_rows:
            table_id = row["table_id"]
            table = next(item for item in self.table_manifest if item["table_id"] == table_id)
            for field in table["headers"]:
                field_stats[(table_id, field)]["denominator"] += 1
        for item in retained_missing:
            stat = field_stats.get((item["table_id"], item["field"]))
            if stat:
                stat["missing_count"] += 1
                stat["categories"][item["category"]] = stat["categories"].get(item["category"], 0) + 1
        with localcontext() as context:
            context.prec = 28
            for stat in field_stats.values():
                if stat["denominator"]:
                    stat["missing_rate"] = decimal_text(Decimal(stat["missing_count"]) / Decimal(stat["denominator"]))
        retained_change_ids = {change_id for audit in self.audits if audit["row_status"] != "excluded" for change_id in audit["change_ids"]}
        retained_changes = [item for item in self.changes if item["change_id"] in retained_change_ids]
        conversion_count = sum(item["action"] == "unit_conversion" for item in retained_changes)
        qc_count = sum(len(audit["qc_flags"]) for audit in self.audits if audit["row_status"] != "excluded")
        group_counts = {
            "exact_duplicate": sum(item["type"] == "exact_duplicate" for item in self.duplicate_groups),
            "primary_key_conflict": sum(item["type"] == "primary_key_conflict" for item in self.duplicate_groups),
            "near_duplicate_candidate": sum(item["type"] == "near_duplicate_candidate" for item in self.duplicate_groups),
            "near_duplicate_kept_separate": sum(item["type"] == "near_duplicate_kept_separate" for item in self.duplicate_groups),
        }
        self.quality = {
            "scope": "Supplied published aggregate transcriptions only; no population-level inference or imputation",
            "denominator_policy": "Field missing rates use retained final rows containing that field; excluded duplicates are excluded from both numerator and denominator",
            "input_rows": len(self.raw_records), "final_rows": len(self.final_rows), "excluded_rows": len(self.excluded_rows),
            "missing_cells_retained": len(retained_missing), "fields": list(field_stats.values()),
            "duplicate_groups": group_counts, "unit_conversions_retained": conversion_count,
            "unit_conversions_all_records": sum(item["action"] == "unit_conversion" for item in self.changes),
            "qc_flags_retained": qc_count, "change_records_all": len(self.changes),
            "cross_checks": {"row_partition": len(self.raw_records) == len(self.final_rows) + len(self.excluded_rows),
                             "missing_numerator": len(retained_missing) == sum(item["missing_count"] for item in field_stats.values()),
                             "conversion_numerator": conversion_count == sum(item["action"] == "unit_conversion" for item in retained_changes)},
        }
        return self.quality

    def quality_markdown(self) -> str:
        q = self.quality
        lines = ["# Data quality report", "", "Synthetic or official status is inherited from the run context; this report describes only supplied transcriptions.",
                 "", f"- Input records: **{q['input_rows']}**", f"- Final retained records: **{q['final_rows']}**",
                 f"- Excluded records: **{q['excluded_rows']}**", f"- Missing cells in retained records: **{q['missing_cells_retained']}**",
                 f"- Unit conversions in retained records: **{q['unit_conversions_retained']}**", f"- QC flags in retained records: **{q['qc_flags_retained']}**",
                 "", "No missing or invalid source value was imputed. No statistical outlier was deleted solely for being an outlier.",
                 "", "## Field missingness", "", "Denominator: retained final rows containing the field.", "",
                 "| Table | Field | Missing | Denominator | Rate | Categories |", "|---|---|---:|---:|---:|---|"]
        for item in q["fields"]:
            lines.append(f"| {item['table_id']} | {item['field']} | {item['missing_count']} | {item['denominator']} | {item['missing_rate']} | {json.dumps(item['categories'], ensure_ascii=False)} |")
        lines.extend(["", "## Duplicate groups", "", "```json", json.dumps(q["duplicate_groups"], ensure_ascii=False, indent=2), "```",
                      "", "## Review and uncertainty", ""])
        uncertainties = self.uncertainty_values()
        lines.extend([f"- {item}" for item in uncertainties] or ["- No unresolved rule or material issue was recorded."])
        return "\n".join(lines) + "\n"

    def write_core(self) -> None:
        atomic_text(self.output / "raw_records.jsonl", jsonl_text(self.raw_records))
        excluded_headers = self.headers + ["exclusion_reason", "kept_record_id", "duplicate_group_id"]
        atomic_text(self.output / "cleaned.csv", csv_bytes(self.headers, self.final_rows))
        atomic_text(self.output / "excluded_records.csv", csv_bytes(excluded_headers, self.excluded_rows))
        atomic_text(self.output / "audit_records.jsonl", jsonl_text(self.audits))
        atomic_text(self.output / "change_records.jsonl", jsonl_text(self.changes))
        missing_headers = ["table_id", "record_id", "field", "source_locator", "original_value", "normalized_value", "category", "reason", "change_id"]
        atomic_text(self.output / "missingness.csv", csv_bytes(missing_headers, self.missingness))
        atomic_json(self.output / "duplicate_review.json", self.duplicate_groups)
        self.write_analysis_evidence()
        atomic_json(self.output / "review_required.json", [item for item in self.issues if not item.get("resolved")])
        atomic_json(self.output / "resolved_rules.json", {"rules": self.config, "rule_sources": self.rule_sources})
        self.make_quality()
        atomic_json(self.output / "quality_report.json", self.quality)
        atomic_text(self.output / "quality_report.md", self.quality_markdown())

    def write_provenance_and_state(self, status: str) -> None:
        decisions = {}
        for name in ("agent_rules.json", "decisions.json", "result_overrides.json"):
            path = self.work / name
            if path.is_file():
                decisions[name] = {"sha256": sha256_file(path), "bytes": path.stat().st_size}
        atomic_json(self.output / "provenance.json", {"case_id": self.case_id, "input_root": str(self.input_root),
            "input_fingerprint": self.input_fingerprint(), "inputs": self.manifest, "tables": [{key: value for key, value in item.items() if key != "config"} for item in self.table_manifest],
            "rule_sources": self.rule_sources, "decision_files": decisions, "status": status,
            "skill_scripts": {name: sha256_file(Path(__file__).with_name(name)) for name in
                              ("cleaning.py", "common.py", "table_io.py", "verify_outputs.py")},
            "started_at": self.started, "finished_at": utc_now(), "python": platform.python_version(),
            "random_seed": None, "randomness_used": False})
        core_names = ["raw_records.jsonl", "cleaned.csv", "excluded_records.csv", "audit_records.jsonl", "change_records.jsonl",
                      "missingness.csv", "duplicate_review.json", "review_required.json", "resolved_rules.json", "analysis_evidence.json",
                      "rule_preflight.json", "next_action.txt", "quality_report.json", "quality_report.md", "provenance.json"]
        atomic_json(self.output / "run_state.json", {"case_id": self.case_id, "input_fingerprint": self.input_fingerprint(),
                    "core_sha256": {name: sha256_file(self.output / name) for name in core_names}})

    @staticmethod
    def evidence_bindings(value: Any) -> list[dict[str, Any]]:
        if not value:
            return []
        if isinstance(value, dict) and isinstance(value.get("bindings"), list):
            return [item for item in value["bindings"] if isinstance(item, dict)]
        if isinstance(value, dict):
            return [value]
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        return []

    def validate_override_evidence(self) -> None:
        """Every non-core numeric override needs independent code and a recomputed value path."""
        for key, value in self.overrides.items():
            paths = numeric_leaf_paths(value)
            if not paths:
                continue
            bindings = self.evidence_bindings(self.override_evidence.get(key))
            for value_path in paths:
                matches = [item for item in bindings if str(item.get("value_path", "")) == value_path]
                if len(matches) != 1:
                    self.issue("contract_evidence_error", f"Numeric override {key}{value_path or ' (scalar)'} is an isolated literal; provide exactly one recompute_path and code_path binding", field=key, value_path=value_path)
                    continue
                binding = matches[0]
                try:
                    recompute = str(binding["recompute_path"])
                    code = binding["code_path"]
                    file_name, separator, pointer = recompute.partition("#")
                    if not separator or Path(file_name).name in ("result.json", "analysis_evidence.json"):
                        raise ValueError("recompute_path must be an independent output JSON file plus JSON Pointer")
                    source_path = output_relative_path(self.output, file_name)
                    code_path = output_relative_path(self.output, code)
                    if code_path.suffix.lower() not in (".py", ".sql") or not code_path.is_file() or code_path.stat().st_size == 0:
                        raise ValueError("code_path must name a nonempty .py or .sql recomputation artifact")
                    observed = value_at_pointer(load_json(source_path), pointer)
                    expected = value_at_pointer(value, value_path)
                    if not isinstance(observed, (int, Decimal)) or isinstance(observed, bool) or Decimal(observed) != Decimal(expected):
                        raise ValueError(f"recomputed value {observed!r} differs from override {expected!r}")
                except Exception as exc:
                    self.issue("contract_evidence_error", f"Numeric override {key}{value_path or ' (scalar)'} evidence is not reproducible: {exc}", field=key, value_path=value_path)

    def write_analysis_evidence(self) -> None:
        atomic_json(self.output / "analysis_evidence.json", self.override_evidence)

    def load_overrides(self) -> None:
        path = self.work / "result_overrides.json"
        if not path.is_file():
            self.override_evidence = {}
            return
        try:
            value = load_json(path)
            if not isinstance(value, dict):
                raise ValueError("root must be an object")
            envelope = "values" in value or "evidence" in value
            override_values = value.get("values", {}) if envelope else value
            self.override_evidence = value.get("evidence", {}) if envelope else {}
            if not isinstance(override_values, dict) or not isinstance(self.override_evidence, dict):
                raise ValueError("values and evidence must be objects")
            properties, _, _ = self.contract_parts()
            for key, item in override_values.items():
                if key.lower() in RESERVED_CONTRACT_FIELDS:
                    self.issue("contract_write_conflict", f"Agent override cannot replace deterministic field {key}")
                elif key not in properties:
                    self.issue("contract_closed", f"Override field {key} is absent from the actual output_contract")
                else:
                    schema_errors = validate_json_schema(item, properties[key], key)
                    for error in schema_errors:
                        self.issue("contract_type_error", f"Override field {error}")
                    self.overrides[key] = item
            for key in self.override_evidence:
                if key not in self.overrides:
                    self.issue("contract_evidence_error", f"Evidence field {key} has no corresponding override", field=key)
            self.validate_override_evidence()
        except Exception as exc:
            self.issue("contract_type_error", f"Cannot read result_overrides.json: {exc}")

    def run_verifier(self) -> tuple[bool, dict[str, Any]]:
        script = Path(__file__).with_name("verify_outputs.py")
        report_path = self.output / "independent_verification.json"
        process = subprocess.run([sys.executable, str(script), "--input", str(self.input_root), "--output", str(self.output),
                                  "--report", str(report_path)], text=True, capture_output=True)
        try:
            report = load_json(report_path)
        except Exception:
            report = {"valid": False, "errors": ["Verifier did not produce a report", process.stdout[-2000:], process.stderr[-2000:]]}
        return process.returncode == 0 and bool(report.get("valid")), report

    def finish(self) -> int:
        self.assemble_outputs()
        self.write_core()
        properties, required, _ = self.contract_parts()
        if self.closed_case_id_conflict:
            self.issue("contract_conflict", "Closed output_contract omits globally required case_id; case_id is emitted for Harbor traceability and success is blocked")
        provisional, unknown_required = self.project_result("partial", self.overrides)
        for key in unknown_required:
            self.issue("unsupported_task", f"Required contract field {key} has no evidence-backed value", field=key)
        atomic_json(self.output / "review_required.json", [item for item in self.issues if not item.get("resolved")])
        unresolved = [item for item in self.issues if not item.get("resolved")]
        status = "failed" if self.fatal and not self.raw_records else ("partial" if unresolved or unknown_required else "success")
        self.make_quality()
        atomic_json(self.output / "quality_report.json", self.quality)
        atomic_text(self.output / "quality_report.md", self.quality_markdown())
        result, _ = self.project_result(status, self.overrides, validate=False)
        atomic_json(self.output / "result.json", result)
        self.write_provenance_and_state(status)
        valid, verification = self.run_verifier()
        if not valid and status == "success":
            status = "partial"
            self.issue("verification_failed", "Independent verification failed; status withheld from success",
                       errors=verification.get("errors", []))
            self.make_quality()
            atomic_json(self.output / "quality_report.json", self.quality)
            atomic_text(self.output / "quality_report.md", self.quality_markdown())
            atomic_json(self.output / "review_required.json", [item for item in self.issues if not item.get("resolved")])
            result, _ = self.project_result(status, self.overrides, validate=False)
            atomic_json(self.output / "result.json", result)
            self.write_provenance_and_state(status)
            valid, verification = self.run_verifier()
        atomic_json(self.output / "run_log.json", {"case_id": self.case_id, "status": status,
                    "started_at": self.started, "finished_at": utc_now(), "independent_valid": valid,
                    "errors": [item for item in self.issues if not item.get("resolved")],
                    "verification_errors": verification.get("errors", [])})
        print(json.dumps({"case_id": self.case_id, "status": status, "input_rows": len(self.raw_records),
                          "final_rows": len(self.final_rows), "changes": len(self.changes),
                          "unresolved_issues": len([item for item in self.issues if not item.get("resolved")]),
                          "independent_valid": valid, "output": str(self.output)}, ensure_ascii=False))
        return 0 if valid and status in ("success", "partial") else 1

    def run(self) -> int:
        self.write_initial_partial()
        try:
            self.load_rules()
            self.load_overrides()
            self.read_all_tables()
            self.rule_preflight()
            self.process_duplicates()
        except Exception as exc:
            self.fatal = True
            self.issue("tool_failure", f"Unexpected cleaning failure; completed records preserved: {type(exc).__name__}: {exc}")
            if not self.preflight_written:
                try:
                    self.rule_preflight()
                except Exception as preflight_exc:
                    fallback_action = (f"Inspect {self.output / 'review_required.json'}, repair the input or rule files, "
                                       "then rerun run")
                    payload = {"status": "failed", "problem_count": 1, "bounded": True, "problem_limit": 100,
                               "problems": [{"kind": "preflight_tool_failure",
                                             "message": f"Rule preflight could not complete: {type(preflight_exc).__name__}: {preflight_exc}"}],
                               "markdown_sources": [], "next_action": fallback_action}
                    atomic_json(self.output / "rule_preflight.json", payload)
                    atomic_text(self.output / "next_action.txt", fallback_action + "\n")
                    self.preflight_written = True
        try:
            return self.finish()
        except Exception as exc:
            message = f"Finalization of run outputs failed; prior partial artifacts are retained: {type(exc).__name__}: {exc}"
            self.fatal = True
            self.issue("tool_failure", message)
            try:
                result, _ = self.project_result("failed", self.overrides, validate=False)
                atomic_json(self.output / "result.json", result)
                sync_finalizer_state(self, self.output, "failed", False, message)
                state_path = self.output / "run_state.json"
                if state_path.is_file():
                    state = load_json(state_path)
                    state["complete"] = False
                    atomic_json(state_path, state)
                atomic_json(self.output / "independent_verification.json", {"valid": False, "errors": [message]})
            except Exception as recovery_exc:
                print(json.dumps({"status": "failed", "recovery_warning": str(recovery_exc)}, ensure_ascii=False))
            print(json.dumps({"case_id": self.case_id, "status": "failed", "independent_valid": False, "error": message}, ensure_ascii=False))
            return 1


def contract_status(properties: dict[str, Any], status: str) -> str:
    schema = properties.get("status", {})
    enum = schema.get("enum") if isinstance(schema, dict) else None
    if isinstance(enum, list) and status not in enum:
        choices = {"success": ["completed", "complete", "ok"], "partial": ["partial", "incomplete"], "failed": ["failed", "error"]}
        return next((item for item in choices[status] if item in enum), status)
    return status


def sync_finalizer_state(engine: Engine, output: Path, status: str, valid: bool, message: str) -> None:
    previous_status = None
    provenance_path = output / "provenance.json"
    if provenance_path.is_file():
        provenance = load_json(provenance_path)
        previous_status = provenance.get("status")
        provenance.update({"status": status, "finalized_at": utc_now(), "previous_status": previous_status})
        atomic_json(provenance_path, provenance)
    state_path = output / "run_state.json"
    if state_path.is_file():
        state = load_json(state_path)
        state["status"] = status
        hashes = state.setdefault("core_sha256", {})
        for name in ("provenance.json", "review_required.json"):
            path = output / name
            if path.is_file() and name in hashes:
                hashes[name] = sha256_file(path)
        atomic_json(state_path, state)
    atomic_json(output / "run_log.json", {"case_id": engine.case_id, "status": status, "finalized_at": utc_now(),
                "previous_status": previous_status, "independent_valid": valid, "message": message})


def finalize(input_root: Path, work: Path, output: Path) -> int:
    """Apply non-reserved contract overrides without repairing or hiding core tampering."""
    engine = Engine(input_root, work, output)
    properties: dict[str, Any] = {}
    try:
        state = load_json(output / "run_state.json")
        current = load_json(output / "result.json")
        if state.get("input_fingerprint") != engine.input_fingerprint():
            raise ValueError("Input fingerprint differs from the completed run")
        engine.case_id = state.get("case_id")
        engine.load_overrides()
        if engine.issues:
            raise ValueError("Input/override errors block finalization: " + "; ".join(item["message"] for item in engine.issues))
        engine.write_analysis_evidence()
        if "analysis_evidence.json" in state.get("core_sha256", {}):
            state["core_sha256"]["analysis_evidence.json"] = sha256_file(output / "analysis_evidence.json")
            atomic_json(output / "run_state.json", state)
        properties, required, _ = engine.contract_parts()
        if engine.closed_case_id_conflict:
            raise ValueError("Closed output_contract omits globally required case_id")
        candidate = dict(current)
        candidate.update(engine.overrides)
        for key, schema in properties.items():
            if key in required and candidate.get(key) is None:
                raise ValueError(f"Required field {key} remains empty")
            if key in candidate:
                schema_errors = validate_json_schema(candidate[key], schema, key)
                if schema_errors:
                    raise ValueError("Contract validation failed: " + "; ".join(schema_errors))
        review_path = output / "review_required.json"
        review = load_json(review_path) if review_path.is_file() else []
        resolved_fields = set(engine.overrides)
        remaining_review = [item for item in review if not (item.get("field") in resolved_fields and
                            item.get("category") in ("unsupported_task", "contract_type_error"))]
        atomic_json(review_path, remaining_review)
        if state.get("core_sha256", {}).get("review_required.json"):
            state["core_sha256"]["review_required.json"] = sha256_file(review_path)
            atomic_json(output / "run_state.json", state)
        old_uncertainty = current.get("uncertainty", [])
        if isinstance(old_uncertainty, str):
            old_uncertainty = old_uncertainty.splitlines()
        source_warnings = [item for item in old_uncertainty if isinstance(item, str) and item.startswith("source_warning:")] if isinstance(old_uncertainty, list) else []
        uncertainty = source_warnings + [f"{item.get('category')}: {item.get('message')}" for item in remaining_review]
        if "uncertainty" in candidate:
            candidate["uncertainty"] = "\n".join(uncertainty) if isinstance(current.get("uncertainty"), str) else uncertainty
        candidate["status"] = contract_status(properties, "partial")
        atomic_json(output / "result.json", candidate)
        valid, report = engine.run_verifier()
        if not valid:
            raise ValueError("Independent verification failed: " + "; ".join(report.get("errors", [])))
        if remaining_review:
            raise ValueError("Unresolved scientific/material reviews remain")
        candidate["status"] = contract_status(properties, "success")
        atomic_json(output / "result.json", candidate)
        valid, report = engine.run_verifier()
        if not valid:
            raise ValueError("Final verification failed after contract projection: " + "; ".join(report.get("errors", [])))
        sync_finalizer_state(engine, output, "success", True, "Finalize verified against unchanged core artifacts")
        valid, report = engine.run_verifier()
        if not valid:
            raise ValueError("Post-state verification failed")
        print(json.dumps({"status": "success", "independent_valid": True, "output": str(output)}))
        return 0
    except Exception as exc:
        message = str(exc)
        try:
            if not properties:
                properties, _, _ = engine.contract_parts()
            current = load_json(output / "result.json")
            current["status"] = contract_status(properties, "partial")
            if "uncertainty" in current:
                if isinstance(current["uncertainty"], list):
                    current["uncertainty"] = list(dict.fromkeys(current["uncertainty"] + [f"verification_failed: {message}"]))
                elif isinstance(current["uncertainty"], str):
                    current["uncertainty"] = (current["uncertainty"] + "\n" if current["uncertainty"] else "") + f"verification_failed: {message}"
            atomic_json(output / "result.json", current)
            review_path = output / "review_required.json"
            review = load_json(review_path) if review_path.is_file() else []
            review.append({"category": "verification_failed", "message": message, "resolved": False})
            atomic_json(review_path, review)
            sync_finalizer_state(engine, output, "partial", False, message)
            report_path = output / "independent_verification.json"
            try:
                report = load_json(report_path)
            except Exception:
                report = {"errors": []}
            report["valid"] = False
            report["errors"] = list(dict.fromkeys(report.get("errors", []) + [message]))
            atomic_json(report_path, report)
        except Exception as recovery_exc:
            print(json.dumps({"status": "partial", "recovery_warning": str(recovery_exc)}, ensure_ascii=False))
        print(json.dumps({"status": "partial", "independent_valid": False, "error": message}, ensure_ascii=False))
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "finalize"):
        command = sub.add_parser(name)
        command.add_argument("--input", type=Path, default=Path("/input"))
        command.add_argument("--work", type=Path, default=Path("/app/work"))
        command.add_argument("--output", type=Path, default=Path("/app/output"))
    args = parser.parse_args()
    if args.command == "run":
        return Engine(args.input, args.work, args.output).run()
    return finalize(args.input, args.work, args.output)


if __name__ == "__main__":
    raise SystemExit(main())
