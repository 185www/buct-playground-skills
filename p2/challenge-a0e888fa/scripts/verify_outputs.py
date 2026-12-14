#!/usr/bin/env python3
"""Independent, read-mostly cross-check of final files; does not import cleaner code."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def types(schema: dict[str, Any]) -> list[str]:
    value = schema.get("type")
    return [value] if isinstance(value, str) else value if isinstance(value, list) else []


def type_valid(value: Any, schema: dict[str, Any]) -> bool:
    for kind in types(schema):
        if kind == "null" and value is None: return True
        if kind == "string" and isinstance(value, str): return True
        if kind == "boolean" and isinstance(value, bool): return True
        if kind == "integer" and isinstance(value, int) and not isinstance(value, bool): return True
        if kind == "number" and isinstance(value, (int, float)) and not isinstance(value, bool): return True
        if kind == "array" and isinstance(value, list): return True
        if kind == "object" and isinstance(value, dict): return True
    return not types(schema)


def exact_affine(value: Decimal, factor: Decimal, offset: Decimal) -> Decimal:
    """Independent exact-arithmetic implementation used only for verification."""
    with localcontext() as context:
        context.prec = max(28, len(value.as_tuple().digits) + len(factor.as_tuple().digits) + 2)
        product = value * factor
    if offset == 0:
        return product
    if product == 0:
        return offset
    minimum_exponent = min(product.as_tuple().exponent, offset.as_tuple().exponent)
    with localcontext() as context:
        context.prec = max(28, max(product.adjusted(), offset.adjusted()) - minimum_exponent + 3)
        return product + offset


def csv_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    errors: list[str] = []
    checks: dict[str, bool] = {}
    metrics: dict[str, Any] = {}

    def check(name: str, condition: bool, message: str) -> None:
        checks[name] = bool(condition)
        if not condition:
            errors.append(message)

    try:
        case = load_json(args.input / "case.json")
        provenance = load_json(args.output / "provenance.json")
        state = load_json(args.output / "run_state.json")
        quality = load_json(args.output / "quality_report.json")
        result = load_json(args.output / "result.json")
        raw = jsonl(args.output / "raw_records.jsonl")
        audits = jsonl(args.output / "audit_records.jsonl")
        changes = jsonl(args.output / "change_records.jsonl")
        cleaned = read_csv(args.output / "cleaned.csv")
        excluded = read_csv(args.output / "excluded_records.csv")
        missing = read_csv(args.output / "missingness.csv")
        duplicates = load_json(args.output / "duplicate_review.json")
        review = load_json(args.output / "review_required.json")
    except Exception as exc:
        report = {"valid": False, "errors": [f"Required output unreadable: {type(exc).__name__}: {exc}"], "checks": checks}
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"valid": False, "errors": report["errors"]}, ensure_ascii=False))
        return 1

    # Recompute source identity from actual input files, independently of the cleaner.
    current_inputs = []
    for path in sorted(item for item in args.input.rglob("*") if item.is_file() and not item.is_symlink()):
        data = path.read_bytes()
        current_inputs.append({"path": path.relative_to(args.input).as_posix(), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    fingerprint = hashlib.sha256(json.dumps(current_inputs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    check("input_fingerprint", state.get("input_fingerprint") == fingerprint == provenance.get("input_fingerprint"), "Input fingerprint is stale")
    for name, expected in state.get("core_sha256", {}).items():
        path = args.output / name
        check(f"hash:{name}", path.is_file() and hash_file(path) == expected, f"Core artifact hash mismatch: {name}")

    audit_by_id = {item["record_id"]: item for item in audits}
    raw_ids = {item["record_id"] for item in raw}
    retained_ids = {item["record_id"] for item in audits if item.get("row_status") != "excluded"}
    excluded_ids = {item["record_id"] for item in audits if item.get("row_status") == "excluded"}
    cleaned_ids = {item["record_id"] for item in cleaned}
    check("audit_unique_ids", len(audit_by_id) == len(audits), "Duplicate audit record IDs")
    check("raw_audit_partition", raw_ids == set(audit_by_id), "Raw and audit record sets differ")
    check("cleaned_retained_set", cleaned_ids == retained_ids, "Final CSV and retained audit set differ")
    check("excluded_audit_set", {item["record_id"] for item in excluded} == excluded_ids, "Excluded CSV and audit set differ")
    check("row_partition_count", len(raw) == len(cleaned) + len(excluded), "Input rows do not equal final plus excluded rows")
    metrics.update(input_rows=len(raw), final_rows=len(cleaned), excluded_rows=len(excluded))
    for key, observed in metrics.items():
        check(f"quality:{key}", quality.get(key) == observed, f"Quality {key}={quality.get(key)!r}; independently recomputed {observed}")

    change_by_id = {item["change_id"]: item for item in changes}
    check("change_unique_ids", len(change_by_id) == len(changes), "Duplicate change IDs")
    for audit in audits:
        for change_id in audit.get("change_ids", []):
            if change_id not in change_by_id:
                errors.append(f"Audit {audit['record_id']} references absent {change_id}")
    for change in changes:
        if change.get("action") == "near_duplicate_keep_separate" and audit_by_id.get(change["record_id"], {}).get("row_status") == "excluded":
            errors.append(f"Excluded record has retained near-duplicate action: {change['change_id']}")
    pointer_cache: dict[str, Any] = {}
    for change in changes:
        for locator in change.get("rule_locator", []):
            file_name, separator, pointer = str(locator).partition("#")
            candidate = Path(file_name)
            path = candidate if candidate.is_absolute() else args.input / candidate
            if not separator or path.suffix.lower() != ".json" or not path.is_file():
                continue
            try:
                if str(path) not in pointer_cache:
                    pointer_cache[str(path)] = load_json(path)
                value = pointer_cache[str(path)]
                for token in pointer.lstrip("/").split("/") if pointer.lstrip("/") else []:
                    token = token.replace("~1", "/").replace("~0", "~")
                    value = value[int(token)] if isinstance(value, list) else value[token]
            except (KeyError, IndexError, ValueError, TypeError):
                errors.append(f"Rule JSON Pointer does not resolve: {locator}")
    check("quality:change_records_all", quality.get("change_records_all") == len(changes), "Change-record count mismatch")
    retained_change_ids = {change_id for audit in audits if audit["record_id"] in retained_ids for change_id in audit.get("change_ids", [])}
    retained_changes = [item for item in changes if item["change_id"] in retained_change_ids]
    conversions = [item for item in retained_changes if item.get("action") == "unit_conversion"]
    all_conversions = [item for item in changes if item.get("action") == "unit_conversion"]
    check("quality:unit_conversions_retained", quality.get("unit_conversions_retained") == len(conversions), "Retained conversion count mismatch")
    check("quality:unit_conversions_all_records", quality.get("unit_conversions_all_records") == len(all_conversions), "All-record conversion count mismatch")
    qc_count = sum(len(audit.get("qc_flags", [])) for audit in audits if audit["record_id"] in retained_ids)
    check("quality:qc_flags_retained", quality.get("qc_flags_retained") == qc_count, "QC flag count mismatch")

    retained_missing = [item for item in missing if item["record_id"] in retained_ids]
    check("quality:missing_cells_retained", quality.get("missing_cells_retained") == len(retained_missing), "Missing-cell numerator mismatch")
    cleaned_by_id = {item["record_id"]: item for item in cleaned}
    for item in retained_missing:
        row = cleaned_by_id.get(item["record_id"])
        if not row or row.get(item["field"]) != item["normalized_value"]:
            errors.append(f"Missingness {item['change_id']} does not match final cell")
        try:
            if Decimal(str(item["original_value"]).strip()) == 0:
                errors.append(f"True zero incorrectly classified as missing: {item['change_id']}")
        except (InvalidOperation, ValueError):
            pass
    denominators: dict[tuple[str, str], int] = {}
    for table in provenance.get("tables", []):
        table_rows = [row for row in cleaned if row.get("table_id") == table.get("table_id")]
        for field in table.get("headers", []):
            denominators[(table["table_id"], field)] = len(table_rows)
    counts: dict[tuple[str, str], list[dict[str, str]]] = {}
    for item in retained_missing:
        counts.setdefault((item["table_id"], item["field"]), []).append(item)
    with localcontext() as context:
        context.prec = 28
        for key, denominator in denominators.items():
            observed = len(counts.get(key, []))
            expected_rate = format(Decimal(observed) / Decimal(denominator), "f") if denominator else None
            matching = [item for item in quality.get("fields", []) if (item.get("table_id"), item.get("field")) == key]
            if len(matching) != 1:
                errors.append(f"Quality field entry absent/duplicated for {key}")
                continue
            stat = matching[0]
            expected_categories: dict[str, int] = {}
            for missing_item in counts.get(key, []):
                category = missing_item["category"]
                expected_categories[category] = expected_categories.get(category, 0) + 1
            if (stat.get("missing_count") != observed or stat.get("denominator") != denominator or
                    stat.get("missing_rate") != expected_rate or stat.get("categories") != expected_categories):
                errors.append(f"Field missingness/category mismatch for {key}: report={stat}, recomputed=({observed},{denominator},{expected_rate},{expected_categories})")

    group_counts = {name: sum(item.get("type") == name for item in duplicates) for name in
                    ("exact_duplicate", "primary_key_conflict", "near_duplicate_candidate", "near_duplicate_kept_separate")}
    check("quality:duplicate_groups", quality.get("duplicate_groups") == group_counts, "Duplicate-group counts differ")
    for group in duplicates:
        if group.get("type") == "near_duplicate_kept_separate" and any(record_id not in retained_ids for record_id in group.get("record_ids", [])):
            errors.append(f"Near-duplicate keep_separate group contains excluded record: {group.get('group_id')}")
        for record_id in group.get("excluded_record_ids", []):
            audit = audit_by_id.get(record_id)
            if not audit or audit.get("row_status") != "excluded":
                errors.append(f"Duplicate group exclusion not reflected in audit: {record_id}")
        keep_id = group.get("keep_record_id")
        if keep_id and keep_id not in retained_ids:
            errors.append(f"Duplicate retained record is not in final table: {keep_id}")

    # Re-evaluate every retained unit formula with Decimal, not a self-reported count.
    for change in conversions:
        try:
            original = Decimal(str(change["original_value"]).strip())
            expected = exact_affine(original, Decimal(change["factor"]), Decimal(change["offset"]))
            converted_at_step = Decimal(str(change["normalized_value"]).strip())
            if converted_at_step != expected:
                errors.append(f"Unit formula/change-value mismatch: {change['change_id']}")
            final_text = cleaned_by_id[change["record_id"]][change["field"]]
            try:
                actual = Decimal(final_text.strip())
            except InvalidOperation:
                later_invalid = any(item["record_id"] == change["record_id"] and item["field"] == change["field"] and
                                    item["change_id"] > change["change_id"] and item.get("action") in ("invalidate_qc", "invalidate_unparseable_numeric")
                                    for item in changes)
                if later_invalid:
                    continue
                raise
            if actual != expected:
                errors.append(f"Unit formula/final-result mismatch: {change['change_id']}")
        except (InvalidOperation, KeyError, ValueError) as exc:
            errors.append(f"Unit conversion cannot be independently recomputed: {change.get('change_id')}: {exc}")

    contract = case.get("output_contract", {})
    if isinstance(contract, dict) and contract:
        properties = contract.get("properties")
        if not isinstance(properties, dict):
            properties = {key: value for key, value in contract.items() if key not in ("$schema", "type", "required", "additionalProperties", "title", "description")}
    else:
        properties = {name: {} for name in ("case_id", "status", "cleaned_records", "quality_report", "sources", "uncertainty", "change_records", "artifacts")}
    if "case_id" not in properties:
        properties = {"case_id": {}, **properties}
    closed_without_case_id = isinstance(contract, dict) and contract.get("additionalProperties") is False and "case_id" not in contract.get("properties", {}) and "case_id" not in {key for key in contract if key not in ("$schema", "type", "required", "additionalProperties", "title", "description")}
    required = contract.get("required", list(properties)) if isinstance(contract, dict) else list(properties)
    check("contract_exact_projection", set(result) == set(properties), f"Result keys {sorted(set(result) - set(properties))} are extra or {sorted(set(properties) - set(result))} are missing")
    check("case_id_exact", result.get("case_id") == case.get("case_id", case.get("id")), "result case_id differs from case.json")
    for key, schema_value in properties.items():
        schema = schema_value if isinstance(schema_value, dict) else {}
        if key in result and result[key] is not None and not type_valid(result[key], schema):
            errors.append(f"Contract type mismatch: {key}")
        if key in result and result[key] is None and result.get("status") in ("success", "completed", "complete", "ok") and not type_valid(result[key], schema):
            errors.append(f"Success contains non-nullable null field: {key}")
    status = result.get("status")
    success = status in ("success", "completed", "complete", "ok")
    if success:
        if closed_without_case_id:
            errors.append("Closed output_contract omits globally required case_id; success is not contract-valid")
        if review:
            errors.append("Success claimed with unresolved review_required entries")
        for key in required:
            if result.get(key) is None:
                errors.append(f"Success claimed with required null field: {key}")
    for field_name in ("cleaned_records", "cleaned_data"):
        embedded = result.get(field_name)
        if isinstance(embedded, list):
            check(f"result_{field_name}_count", len(embedded) == len(cleaned), f"result {field_name} count differs from final CSV")
            embedded_by_id = {item.get("record_id"): item for item in embedded if isinstance(item, dict)}
            if len(embedded_by_id) != len(embedded):
                errors.append(f"result {field_name} has missing/duplicate record IDs")
            for final_row in cleaned:
                projected = embedded_by_id.get(final_row.get("record_id"))
                if projected is None:
                    errors.append(f"result {field_name} absent record {final_row.get('record_id')}")
                    continue
                for column, final_value in final_row.items():
                    if column not in projected:
                        if final_value != "":
                            errors.append(f"result {field_name} lacks populated column {column} for {final_row['record_id']}")
                        continue
                    if csv_text(projected[column]) != final_value:
                        errors.append(f"result {field_name} content mismatch at {final_row['record_id']}:{column}")
                for column in set(projected) - set(final_row):
                    errors.append(f"result {field_name} extra record column {column}")
    embedded_changes = result.get("change_records")
    if isinstance(embedded_changes, list):
        if all(isinstance(item, dict) for item in embedded_changes):
            check("result_change_records_exact", embedded_changes == changes, "result change_records objects differ from JSONL")
        elif all(isinstance(item, str) for item in embedded_changes):
            check("result_change_records_exact", embedded_changes == [item["change_id"] for item in changes], "result change ID sequence differs from JSONL")
        else:
            errors.append("result change_records mixes object/string entries")
    if isinstance(result.get("quality_report"), dict):
        check("result_quality_report_exact", result["quality_report"] == quality, "Embedded result quality_report differs from quality_report.json")
    elif isinstance(result.get("quality_report"), str):
        try:
            check("result_quality_report_exact", json.loads(result["quality_report"]) == quality, "Serialized result quality_report differs")
        except json.JSONDecodeError:
            errors.append("Serialized result quality_report is not valid JSON")
    if isinstance(result.get("duplicate_groups"), list):
        check("result_duplicate_groups_exact", result["duplicate_groups"] == duplicates, "Embedded duplicate groups differ")
    if isinstance(result.get("sources"), list):
        if all(isinstance(item, dict) for item in result["sources"]):
            expected_sources = [{"path": item["path"], "sha256": item["sha256"], "role": item["role"]} for item in provenance.get("inputs", [])]
            check("result_sources_exact", result["sources"] == expected_sources, "Embedded sources differ from provenance")
        elif all(isinstance(item, str) for item in result["sources"]):
            check("result_sources_exact", result["sources"] == [item["path"] for item in provenance.get("inputs", [])], "Source path sequence differs")

    metrics.update(missing_cells_retained=len(retained_missing), unit_conversions_retained=len(conversions),
                   qc_flags_retained=qc_count, duplicate_groups=group_counts, unresolved_reviews=len(review))
    report = {"valid": not errors, "errors": list(dict.fromkeys(errors)), "checks": checks, "metrics": metrics,
              "method": "Independent reread of input hashes, final CSV, raw/audit/change JSONL, missingness CSV and duplicate groups"}
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"valid": report["valid"], "error_count": len(report["errors"]), "metrics": metrics}, ensure_ascii=False))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
