#!/usr/bin/env python3
"""Independent, read-mostly cross-check of final files; does not import cleaner code."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON number is not supported: {value}")


def json_loads(text: str) -> Any:
    return json.loads(text, parse_float=Decimal, parse_constant=_reject_json_constant)


def load_json(path: Path) -> Any:
    return json_loads(path.read_text(encoding="utf-8-sig"))


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def jsonl(path: Path) -> list[dict[str, Any]]:
    return [json_loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_source_rows(path: Path, table: dict[str, Any]) -> tuple[list[str], dict[int, dict[str, Any]]]:
    """Read actual CSV/JSON cells by source record number and header name."""
    suffix = path.suffix.lower()
    if suffix in (".json", ".jsonl"):
        if suffix == ".jsonl":
            value = [json_loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        else:
            value = load_json(path)
        if isinstance(value, dict):
            for key in ("records", "rows", "data"):
                if isinstance(value.get(key), list):
                    value = value[key]
                    break
        if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
            raise ValueError("JSON source is not an array of objects")
        headers: list[str] = []
        for row in value:
            for key in row:
                if key not in headers:
                    headers.append(key)
        return headers, {index: {key: row.get(key) for key in headers} for index, row in enumerate(value, start=1)}
    if suffix not in (".csv", ".tsv", ".txt"):
        raise ValueError(f"Independent source oracle supports CSV/JSON only, not {suffix}")
    encoding = table.get("encoding") or "utf-8-sig"
    text = path.read_bytes().decode(encoding)
    delimiter = table.get("delimiter")
    if delimiter is None:
        if suffix == ".tsv":
            delimiter = "\t"
        else:
            try:
                delimiter = csv.Sniffer().sniff(text[:16384], delimiters=",;\t|").delimiter
            except csv.Error:
                delimiter = ","
    reader = csv.reader(text.splitlines(keepends=True), delimiter=delimiter, strict=True)
    matrix = list(reader)
    if not matrix:
        raise ValueError("Source table has no header")
    headers = [str(item) for item in matrix[0]]
    rows = {index: dict(zip(headers, values)) for index, values in enumerate(matrix[1:], start=2) if values}
    return headers, rows


def xlsx_cell_value(value: Any) -> Any:
    """Match the cleaner's declared XLSX cell normalization, independently computed."""
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Non-finite XLSX numeric cell")
        return Decimal(str(value))
    return value


def read_xlsx_sheets(path: Path) -> dict[str, tuple[list[str], dict[int, dict[str, Any]]]]:
    """Independent XLSX reread via openpyxl; returns sheet -> (headers, row-number map)."""
    try:
        import openpyxl  # type: ignore
    except ImportError as exc:
        raise ModuleNotFoundError("XLSX source oracle requires openpyxl") from exc
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=False)
    sheets: dict[str, tuple[list[str], dict[int, dict[str, Any]]]] = {}
    try:
        for sheet in workbook.worksheets:
            values = [list(row) for row in sheet.iter_rows(values_only=True)]
            if not values:
                sheets[sheet.title] = ([], {})
                continue
            headers = [str(item) if item is not None else "" for item in values[0]]
            if not headers or all(not header.strip() for header in headers):
                raise ValueError(f"XLSX sheet {sheet.title} has a missing header row")
            if any(not header.strip() for header in headers):
                raise ValueError(f"XLSX sheet {sheet.title} has a blank column name")
            if len(set(headers)) != len(headers):
                raise ValueError(f"XLSX sheet {sheet.title} has duplicate column names")
            rows: dict[int, dict[str, Any]] = {}
            for row_number, row in enumerate(values[1:], start=2):
                padded = list(row[:len(headers)]) + [None] * max(0, len(headers) - len(row))
                rows[row_number] = {key: xlsx_cell_value(value) for key, value in zip(headers, padded)}
            sheets[sheet.title] = (headers, rows)
    finally:
        workbook.close()
    return sheets


def pointer_value(value: Any, pointer: str) -> Any:
    for token in pointer.lstrip("/").split("/") if pointer.lstrip("/") else []:
        token = token.replace("~1", "/").replace("~0", "~")
        value = value[int(token)] if isinstance(value, list) else value[token]
    return value


def numeric_paths(value: Any, path: str = "") -> list[str]:
    if isinstance(value, (int, Decimal)) and not isinstance(value, bool):
        return [path]
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            escaped = str(key).replace("~", "~0").replace("/", "~1")
            found.extend(numeric_paths(item, f"{path}/{escaped}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(numeric_paths(item, f"{path}/{index}"))
    return found


def normalized_contract(contract: Any) -> tuple[dict[str, dict[str, Any]], list[str], bool, bool]:
    if not isinstance(contract, (dict, list)) or not contract:
        return {}, [], False, False
    closed = isinstance(contract, dict) and contract.get("additionalProperties") is False
    if isinstance(contract, list):
        raw = contract
    elif isinstance(contract.get("properties"), dict):
        raw = contract["properties"]
    elif "fields" in contract and isinstance(contract.get("fields"), (dict, list)):
        raw = contract["fields"]
    else:
        raw = {key: value for key, value in contract.items()
               if key not in ("$schema", "type", "required", "additionalProperties", "title", "description")}
    properties: dict[str, dict[str, Any]] = {}
    item_required: set[str] = set()
    if isinstance(raw, dict):
        properties = {str(key): value if isinstance(value, dict) else {} for key, value in raw.items()}
    else:
        for item in raw:
            if isinstance(item, str):
                properties[item] = {}
            elif isinstance(item, dict):
                name = item.get("name", item.get("field", item.get("key")))
                if name is None and len(item) == 1:
                    name, schema = next(iter(item.items()))
                    properties[str(name)] = schema if isinstance(schema, dict) else {}
                elif name is not None:
                    schema = dict(item.get("schema", {})) if isinstance(item.get("schema", {}), dict) else {}
                    schema.update({key: value for key, value in item.items() if key not in ("name", "field", "key", "schema", "required")})
                    properties[str(name)] = schema
                    if item.get("required") is True:
                        item_required.add(str(name))
    required = contract.get("required") if isinstance(contract, dict) else None
    if not isinstance(required, list):
        required = list(properties) if not item_required else [key for key in properties if key in item_required]
    return properties, [str(key) for key in required], closed, "case_id" in properties


def normalize_unit(value: Any) -> str:
    return str(value or "").strip().replace("μ", "u").replace("µ", "u").replace("·", "*").replace(" ", "").replace("^", "").lower()


def finite_division(numerator: Decimal, denominator: Decimal) -> Decimal | None:
    from fractions import Fraction
    if denominator == 0:
        return None
    value = Fraction(numerator) / Fraction(denominator)
    divisor = value.denominator
    twos = fives = 0
    while divisor % 2 == 0:
        divisor //= 2
        twos += 1
    while divisor % 5 == 0:
        divisor //= 5
        fives += 1
    if divisor != 1:
        return None
    scale = max(twos, fives)
    coefficient = value.numerator * 2 ** (scale - twos) * 5 ** (scale - fives)
    return Decimal((1 if coefficient < 0 else 0, tuple(int(item) for item in str(abs(coefficient))), -scale))


def unit_factor(source: Any, target: Any) -> tuple[str, Decimal] | None:
    mass = {"g": Decimal("1"), "kg": Decimal("1000"), "mg": Decimal("0.001"), "ug": Decimal("0.000001"), "ng": Decimal("0.000000001"), "pg": Decimal("0.000000000001")}
    volume = {"l": Decimal("1"), "dl": Decimal("0.1"), "ml": Decimal("0.001"), "ul": Decimal("0.000001")}
    amount = {"mol": Decimal("1"), "mmol": Decimal("0.001"), "umol": Decimal("0.000001"), "nmol": Decimal("0.000000001")}
    registry: dict[str, tuple[str, Decimal]] = {}
    for numerator, dimension in ((mass, "mass/volume"), (amount, "amount/volume")):
        for left, left_factor in numerator.items():
            for right, right_factor in volume.items():
                for spelling in (f"{left}/{right}", f"{left}*{right}-1", f"{left}{right}-1"):
                    registry[spelling] = (dimension, left_factor / right_factor)
    source_info, target_info = registry.get(normalize_unit(source)), registry.get(normalize_unit(target))
    if source_info and target_info and source_info[0] == target_info[0]:
        return source_info[0], finite_division(source_info[1], target_info[1])
    return None


def types(schema: dict[str, Any]) -> list[str]:
    value = schema.get("type")
    return [value] if isinstance(value, str) else value if isinstance(value, list) else []


def type_valid(value: Any, schema: dict[str, Any]) -> bool:
    for kind in types(schema):
        if kind == "null" and value is None: return True
        if kind == "string" and isinstance(value, str): return True
        if kind == "boolean" and isinstance(value, bool): return True
        if kind == "integer" and isinstance(value, int) and not isinstance(value, bool): return True
        if kind == "number" and isinstance(value, (int, float, Decimal)) and not isinstance(value, bool): return True
        if kind == "array" and isinstance(value, list): return True
        if kind == "object" and isinstance(value, dict): return True
    return not types(schema)


def schema_errors(value: Any, schema: dict[str, Any], path: str) -> list[str]:
    """Independent recursive checks for the contract features used by the cleaner."""
    if not isinstance(schema, dict):
        return []
    if types(schema) and not type_valid(value, schema):
        return [f"{path}: expected type {types(schema)}, got {type(value).__name__}"]
    errors: list[str] = []
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: value differs from const")
    enum = schema.get("enum")
    if isinstance(enum, list) and value not in enum:
        errors.append(f"{path}: value is not in enum")
    if value is None:
        return errors
    if isinstance(value, dict):
        required = schema.get("required", [])
        if isinstance(required, list):
            for key in required:
                if key not in value:
                    errors.append(f"{path}: missing required property {key}")
        properties = schema.get("properties", {})
        if isinstance(properties, dict):
            for key, nested_schema in properties.items():
                if key in value and isinstance(nested_schema, dict):
                    errors.extend(schema_errors(value[key], nested_schema, f"{path}.{key}"))
        additional = schema.get("additionalProperties", True)
        known = set(properties) if isinstance(properties, dict) else set()
        extras = [key for key in value if key not in known]
        if additional is False:
            for key in extras:
                errors.append(f"{path}: additionalProperties forbids {key}")
        elif isinstance(additional, dict):
            for key in extras:
                errors.extend(schema_errors(value[key], additional, f"{path}.{key}"))
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            errors.extend(schema_errors(item, schema["items"], f"{path}[{index}]"))
    return errors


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


def compact_json(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Non-finite Decimal")
        return format(value, "f")
    if isinstance(value, float):
        raise TypeError("Binary float reached independent CSV comparison")
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, dict):
        return "{" + ",".join(json.dumps(str(key), ensure_ascii=False) + ":" + compact_json(nested)
                                  for key, nested in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(compact_json(item) for item in value) + "]"
    raise TypeError(f"Unsupported embedded value: {type(value).__name__}")


def csv_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return compact_json(value)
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

    lineage_by_table = {item.get("table_id"): item.get("lineage", {}) for item in provenance.get("tables", [])}

    # Independent source-cell oracle: never use raw/audit output as the source of truth.
    readable_suffixes = (".csv", ".tsv", ".txt", ".json", ".jsonl")
    source_table_cache: dict[str, tuple[list[str], dict[int, dict[str, Any]]]] = {}
    xlsx_cache: dict[str, dict[str, tuple[list[str], dict[int, dict[str, Any]]]]] = {}
    xlsx_unsupported: set[str] = set()
    source_cells: dict[str, dict[str, Any]] = {}
    source_locations: dict[str, dict[str, Any]] = {}
    unsupported_record_ids: set[str] = set()
    oracle_tables: list[str] = []
    oracle_unsupported: list[str] = []
    checked_xlsx_records = 0
    for table in provenance.get("tables", []):
        relative = str(table.get("path"))
        path = args.input / relative
        suffix = path.suffix.lower()
        if suffix == ".xlsx":
            try:
                import openpyxl  # noqa: F401
            except ImportError:
                oracle_unsupported.append(f"{relative}: XLSX source oracle requires openpyxl")
                xlsx_unsupported.add(relative)
                continue
        if not path.is_file() or hash_file(path) != table.get("sha256"):
            errors.append(f"Independent source table hash/path differs from provenance: {relative}")
            continue
        if suffix == ".xlsx":
            try:
                xlsx_cache[relative] = read_xlsx_sheets(path)
                if relative not in oracle_tables:
                    oracle_tables.append(relative)
            except Exception as exc:
                errors.append(f"Independent XLSX source table cannot be read: {relative}: {exc}")
        elif suffix in readable_suffixes:
            try:
                source_table_cache[relative] = read_source_rows(path, table)
                if relative not in oracle_tables:
                    oracle_tables.append(relative)
            except Exception as exc:
                errors.append(f"Independent source table cannot be read: {relative}: {exc}")
        else:
            oracle_unsupported.append(f"{relative}: no independent cell oracle for {suffix}")
    for record in raw:
        record_id = record.get("record_id")
        source = record.get("source", {})
        relative = str(source.get("path"))
        suffix = Path(relative).suffix.lower()
        if suffix == ".xlsx" and relative in xlsx_unsupported:
            unsupported_record_ids.add(str(record_id))
            continue
        try:
            row_number = int(source.get("source_row"))
            sheet_name = None
            if suffix == ".xlsx":
                sheets = xlsx_cache[relative]
                sheet_name = source.get("sheet")
                if sheet_name is None and len(sheets) == 1:
                    sheet_name = next(iter(sheets))
                if sheet_name not in sheets:
                    raise ValueError(f"sheet {sheet_name!r} absent from independent XLSX source")
                headers, rows = sheets[sheet_name]
            else:
                headers, rows = source_table_cache[relative]
            actual = rows[row_number]
            original = record.get("original_record")
            if set(original) != set(headers) or any(original.get(key) != actual.get(key) for key in headers):
                errors.append(f"Raw source-cell mismatch at {record_id}: {relative} record {row_number}")
            expected_locator = f"{relative}#record={row_number}"
            if source.get("locator") != expected_locator:
                errors.append(f"Raw source locator mismatch at {record_id}: {source.get('locator')} != {expected_locator}")
            source_cells[str(record_id)] = actual
            location = {"path": relative, "source_row": row_number, "locator": expected_locator}
            if suffix == ".xlsx":
                location["sheet"] = str(sheet_name)
                checked_xlsx_records += 1
            source_locations[str(record_id)] = location
        except Exception as exc:
            if suffix in (*readable_suffixes, ".xlsx"):
                errors.append(f"Raw source cell cannot be independently resolved for {record_id}: {exc}")
            else:
                unsupported_record_ids.add(str(record_id))
    check("source_oracle_rows", len(source_cells) + len(unsupported_record_ids) == len(raw),
          "Not every raw record was bound to an independent source row or disclosed as unsupported")
    for audit in audits:
        if str(audit.get("record_id")) in unsupported_record_ids:
            continue
        actual = source_cells.get(str(audit.get("record_id")), {})
        if audit.get("original_record") != actual:
            errors.append(f"Audit original_record differs from independent source cells: {audit.get('record_id')}")
    metrics["source_oracle"] = {"checked_tables": oracle_tables, "checked_raw_records": len(source_cells),
                                "checked_xlsx_records": checked_xlsx_records,
                                "unsupported_tables": oracle_unsupported, "unsupported_raw_records": len(unsupported_record_ids)}

    pointer_cache: dict[str, Any] = {}

    def resolve_rule_locator(locator: Any) -> Any:
        file_name, separator, pointer = str(locator).partition("#")
        path = Path(file_name)
        if not path.is_absolute():
            path = args.input / path
        if not separator or path.suffix.lower() != ".json" or not path.is_file():
            raise ValueError(f"Unsupported or absent JSON rule locator: {locator}")
        key = str(path)
        if key not in pointer_cache:
            pointer_cache[key] = load_json(path)
        return pointer_value(pointer_cache[key], pointer)

    def located_field_rules(change: dict[str, Any]) -> list[dict[str, Any]]:
        found = []
        for locator in reversed(change.get("rule_locator", [])):
            try:
                value = resolve_rule_locator(locator)
                if isinstance(value, dict):
                    found.append(value)
            except Exception as exc:
                errors.append(f"Rule locator cannot be independently read for {change.get('change_id')}: {exc}")
        return found

    def row_id(row: dict[str, Any]) -> Any:
        lineage = lineage_by_table.get(row.get("table_id"), {})
        column = lineage.get("internal_id_column")
        if column:
            return row.get(column)
        return row.get("_clean_record_id") or row.get("record_id")

    audit_by_id = {item["record_id"]: item for item in audits}
    raw_by_id = {item["record_id"]: item for item in raw}
    raw_ids = set(raw_by_id)
    retained_ids = {item["record_id"] for item in audits if item.get("row_status") != "excluded"}
    excluded_ids = {item["record_id"] for item in audits if item.get("row_status") == "excluded"}
    cleaned_ids = {row_id(item) for item in cleaned}
    check("audit_unique_ids", len(audit_by_id) == len(audits), "Duplicate audit record IDs")
    check("raw_unique_ids", len(raw_by_id) == len(raw), "Duplicate raw record IDs")
    check("cleaned_unique_ids", len(cleaned_ids) == len(cleaned), "Duplicate internal IDs in final CSV")
    check("raw_audit_partition", raw_ids == set(audit_by_id), "Raw and audit record sets differ")
    check("cleaned_retained_set", cleaned_ids == retained_ids, "Final CSV and retained audit set differ")
    check("excluded_audit_set", {row_id(item) for item in excluded} == excluded_ids, "Excluded CSV and audit set differ")
    for table_id, lineage in lineage_by_table.items():
        source_column = lineage.get("source_record_id_column")
        if not source_column:
            continue
        for final_row in [*cleaned, *excluded]:
            if final_row.get("table_id") != table_id:
                continue
            source_record = raw_by_id.get(row_id(final_row), {}).get("original_record", {})
            if final_row.get(source_column) != csv_text(source_record.get(source_column)):
                errors.append(f"Source {source_column} was not preserved for {row_id(final_row)}")
    check("row_partition_count", len(raw) == len(cleaned) + len(excluded), "Input rows do not equal final plus excluded rows")
    metrics.update(input_rows=len(raw), final_rows=len(cleaned), excluded_rows=len(excluded))
    for key in ("input_rows", "final_rows", "excluded_rows"):
        observed = metrics[key]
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
        if str(change.get("record_id")) in unsupported_record_ids:
            continue
        actual_source = source_cells.get(str(change.get("record_id")))
        if actual_source is None or change.get("field") not in actual_source:
            errors.append(f"Change original field is absent from independent source: {change.get('change_id')}")
        elif change.get("original_value") != actual_source.get(change.get("field")):
            errors.append(f"Change original_value differs from independent source cell: {change.get('change_id')}")
        expected_source = source_locations.get(str(change.get("record_id")), {})
        if any(change.get("source", {}).get(key) != value for key, value in expected_source.items()):
            errors.append(f"Change source locator differs from independent source row: {change.get('change_id')}")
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
    # Read actual rule documents and independently compare the executed primary key.
    actual_primary_key: list[str] | None = None
    def scan_primary_key(value: Any) -> None:
        nonlocal actual_primary_key
        if isinstance(value, dict):
            for key, item in value.items():
                if key in ("primary_key", "primaryKey") and isinstance(item, (str, list)):
                    actual_primary_key = [str(part) for part in (item if isinstance(item, list) else [item])]
                if key == "duplicates" and isinstance(item, dict):
                    nested = item.get("keys", item.get("key"))
                    if isinstance(nested, (str, list)):
                        actual_primary_key = [str(part) for part in (nested if isinstance(nested, list) else [nested])]
                scan_primary_key(item)
        elif isinstance(value, list):
            for item in value:
                scan_primary_key(item)
    json_rule_sources: list[str] = []
    non_json_rule_sources: list[str] = []
    absent_json_sources: list[str] = []
    for source in provenance.get("rule_sources", []):
        file_name = str(source.get("path", ""))
        path = Path(file_name)
        if not path.is_absolute():
            path = args.input / path
        if path.suffix.lower() != ".json":
            non_json_rule_sources.append(file_name)
            continue
        if not path.is_file():
            if path.is_absolute():
                absent_json_sources.append(file_name)
            else:
                errors.append(f"Rule source file is absent: {file_name}")
            continue
        try:
            if hash_file(path) != source.get("sha256"):
                errors.append(f"Rule source hash differs from provenance: {file_name}")
            scan_primary_key(load_json(path))
            json_rule_sources.append(file_name)
        except Exception as exc:
            errors.append(f"Rule source cannot be independently read: {file_name}: {exc}")
    metrics["rule_oracle"] = {"json_value_checked_sources": json_rule_sources,
                              "non_json_value_unverified_sources": non_json_rule_sources,
                              "absent_json_unverified_sources": absent_json_sources}
    if actual_primary_key is not None:
        for audit in audits:
            declared = audit.get("primary_key")
            if declared is not None and list(declared) != actual_primary_key:
                errors.append(f"Audit primary key differs from actual rule {actual_primary_key}: {audit.get('record_id')}")
        for group in duplicates:
            if group.get("type") in ("exact_duplicate", "primary_key_conflict") and list(group.get("primary_key", {})) != actual_primary_key:
                errors.append(f"Duplicate group primary key differs from actual rule {actual_primary_key}: {group.get('group_id')}")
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
    cleaned_by_id = {row_id(item): item for item in cleaned}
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
    def conversion_candidates(rule: dict[str, Any]) -> list[dict[str, Any]]:
        raw = rule.get("conversions", [])
        if isinstance(raw, dict):
            candidates = [dict(value, conversion_id=key) if isinstance(value, dict) else {"conversion_id": key, "factor": value}
                          for key, value in raw.items()]
        else:
            candidates = [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
        if "factor" in rule or "conversion_factor" in rule:
            candidates.append(rule)
        return candidates

    for change in conversions:
        try:
            source_unit, target_unit = change["source_unit"], change["target_unit"]
            expected_factor = expected_offset = None
            expected_direction = None
            explicit_match = False
            located_rules = located_field_rules(change)
            for rule in located_rules:
                for candidate in conversion_candidates(rule):
                    from_unit = candidate.get("from_unit", candidate.get("source_unit"))
                    to_unit = candidate.get("to_unit", candidate.get("target_unit"))
                    direct = from_unit is not None and normalize_unit(from_unit) == normalize_unit(source_unit) and normalize_unit(to_unit) == normalize_unit(target_unit)
                    reverse = from_unit is not None and normalize_unit(from_unit) == normalize_unit(target_unit) and normalize_unit(to_unit) == normalize_unit(source_unit)
                    unspecified = from_unit is None and to_unit is None
                    candidate_id = str(candidate.get("conversion_id", candidate.get("rule_id", "explicit_conversion")))
                    if not (direct or reverse or unspecified):
                        continue
                    if candidate_id != change.get("rule") and change.get("rule") != "si_exact_ratio":
                        continue
                    expected_factor = Decimal(str(candidate.get("factor", candidate.get("conversion_factor"))))
                    expected_offset = Decimal(str(candidate.get("offset", "0")))
                    expected_direction = "reverse" if reverse else "forward"
                    if reverse:
                        expected_factor = finite_division(Decimal(1), expected_factor)
                        if expected_factor is None:
                            raise ValueError("reverse factor is not finitely representable")
                        expected_offset = -exact_affine(expected_offset, expected_factor, Decimal(0))
                    if candidate.get("dimension") is not None and candidate.get("dimension") != change.get("dimension"):
                        errors.append(f"Unit dimension differs from located rule: {change['change_id']}")
                    explicit_match = True
                    break
                if explicit_match:
                    break
            if not explicit_match:
                standard = unit_factor(source_unit, target_unit)
                if change.get("rule") == "same_unit" and normalize_unit(source_unit) == normalize_unit(target_unit):
                    expected_factor, expected_offset, expected_direction = Decimal(1), Decimal(0), "identity"
                elif change.get("rule") == "si_exact_ratio" and standard:
                    expected_factor, expected_offset, expected_direction = standard[1], Decimal(0), "forward"
                elif change.get("basis") == "explicit_rule_with_dimension_check":
                    if not located_rules:
                        metrics["unverified_explicit_unit_rules"] = metrics.get("unverified_explicit_unit_rules", 0) + 1
                    else:
                        raise ValueError("no located conversion with the executed rule ID, units and direction")
            if expected_factor is not None and (Decimal(change["factor"]) != expected_factor or Decimal(change["offset"]) != expected_offset):
                errors.append(f"Unit factor/offset differs from actual located rule: {change['change_id']}")
            if expected_direction is not None and change.get("direction") != expected_direction:
                errors.append(f"Unit direction differs from actual located rule: {change['change_id']}")
        except Exception as exc:
            errors.append(f"Located unit rule cannot be independently compared: {change.get('change_id')}: {exc}")

    def qc_bound(rule: dict[str, Any], name: str) -> Any:
        qc = rule.get("qc", {}) if isinstance(rule.get("qc"), dict) else {}
        aliases = {"minimum": ("minimum", "min"), "maximum": ("maximum", "max"),
                   "soft_minimum": ("soft_minimum", "soft_min"), "soft_maximum": ("soft_maximum", "soft_max")}
        for key in aliases[name]:
            if key in qc:
                return qc[key]
            if key in rule and name in ("minimum", "maximum"):
                return rule[key]
        valid_range = qc.get("valid_range")
        if isinstance(valid_range, list) and len(valid_range) == 2 and name in ("minimum", "maximum"):
            return valid_range[0 if name == "minimum" else 1]
        return None

    for change in [item for item in changes if isinstance(item.get("qc_flag"), dict)]:
        flag = change["qc_flag"]
        try:
            bound = None
            actual_action = None
            located_rules = located_field_rules(change)
            for rule in located_rules:
                bound = qc_bound(rule, flag["bound"])
                qc = rule.get("qc", {}) if isinstance(rule.get("qc"), dict) else {}
                actual_action = "flag_keep" if flag["bound"].startswith("soft") else str(qc.get("action", qc.get("out_of_range_action", "flag_keep"))).lower()
                if bound is not None:
                    break
            if bound is None:
                metrics["unverified_qc_rules"] = metrics.get("unverified_qc_rules", 0) + 1
                continue
            if Decimal(str(flag["bound_value"])) != Decimal(str(bound)):
                errors.append(f"QC bound differs from actual located rule: {change['change_id']}")
            if flag.get("action") != actual_action:
                errors.append(f"QC action differs from actual located rule: {change['change_id']}")
            value, limit = Decimal(str(flag["value"])), Decimal(str(bound))
            violation = value < limit if flag["bound"] in ("minimum", "soft_minimum") else value > limit
            if not violation:
                errors.append(f"QC flag is not justified by actual located bound: {change['change_id']}")
        except Exception as exc:
            errors.append(f"QC rule cannot be independently compared: {change.get('change_id')}: {exc}")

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
    properties, required, closed, case_id_declared = normalized_contract(contract)
    if not properties:
        names = ("case_id", "status", "cleaned_records", "quality_report", "sources", "uncertainty", "change_records", "artifacts")
        properties = {name: {} for name in names}
        required = list(names)
        case_id_declared = True
    if not case_id_declared:
        properties = {"case_id": {}, **properties}
        required = ["case_id", *[key for key in required if key != "case_id"]]
    closed_without_case_id = closed and not case_id_declared
    check("contract_exact_projection", set(result) == set(properties), f"Result keys {sorted(set(result) - set(properties))} are extra or {sorted(set(properties) - set(result))} are missing")
    check("case_id_exact", result.get("case_id") == case.get("case_id", case.get("id")), "result case_id differs from case.json")
    for key, schema_value in properties.items():
        schema = schema_value if isinstance(schema_value, dict) else {}
        if key in result and result[key] is not None:
            errors.extend(schema_errors(result[key], schema, key))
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

    core_fields = {"case_id", "status", "sources", "uncertainty", "change_records", "cleaned_records",
                   "cleaned_data", "records", "rows", "quality_report", "artifacts", "excluded_records",
                   "duplicate_groups", "rules", "rule_table"}
    try:
        evidence = load_json(args.output / "analysis_evidence.json") if (args.output / "analysis_evidence.json").is_file() else {}
    except Exception as exc:
        evidence = {}
        errors.append(f"Numeric evidence file is unreadable: {exc}")
    def independent_output_path(name: Any) -> Path:
        path = Path(str(name))
        resolved = path.resolve() if path.is_absolute() else (args.output / path).resolve()
        root = args.output.resolve()
        if resolved != root and root not in resolved.parents:
            raise ValueError("evidence path escapes output")
        return resolved
    for key, value in result.items():
        if key in core_fields or value is None:
            continue
        paths = numeric_paths(value)
        if not paths:
            continue
        raw_binding = evidence.get(key, {}) if isinstance(evidence, dict) else {}
        if not raw_binding:
            bindings = []
        elif isinstance(raw_binding, dict) and isinstance(raw_binding.get("bindings"), list):
            bindings = raw_binding["bindings"]
        elif isinstance(raw_binding, dict):
            bindings = [raw_binding]
        elif isinstance(raw_binding, list):
            bindings = raw_binding
        else:
            bindings = []
        for value_path in paths:
            matches = [item for item in bindings if isinstance(item, dict) and str(item.get("value_path", "")) == value_path]
            if len(matches) != 1:
                errors.append(f"Isolated numeric result lacks one recomputation binding: {key}{value_path}")
                continue
            try:
                binding = matches[0]
                recompute = str(binding["recompute_path"])
                file_name, separator, pointer = recompute.partition("#")
                if not separator or Path(file_name).name in ("result.json", "analysis_evidence.json"):
                    raise ValueError("recompute_path must target independent JSON plus a pointer")
                source_path = independent_output_path(file_name)
                code_path = independent_output_path(binding["code_path"])
                if code_path.suffix.lower() not in (".py", ".sql") or not code_path.is_file() or code_path.stat().st_size == 0:
                    raise ValueError("missing nonempty .py/.sql recomputation code")
                observed = pointer_value(load_json(source_path), pointer)
                expected = pointer_value(value, value_path)
                if not isinstance(observed, (int, Decimal)) or isinstance(observed, bool) or Decimal(observed) != Decimal(expected):
                    raise ValueError(f"recomputed {observed!r} != result {expected!r}")
            except Exception as exc:
                errors.append(f"Numeric result evidence is not independently reproducible: {key}{value_path}: {exc}")

    for field_name in ("records", "cleaned_records", "cleaned_data", "rows"):
        if field_name not in properties:
            continue
        embedded = result.get(field_name)
        if isinstance(embedded, list):
            check(f"result_{field_name}_count", len(embedded) == len(cleaned), f"result {field_name} count differs from final CSV")
            embedded_by_id = {row_id(item): item for item in embedded if isinstance(item, dict)}
            if len(embedded_by_id) != len(embedded):
                errors.append(f"result {field_name} has missing/duplicate internal record IDs")
            for final_row in cleaned:
                internal_id = row_id(final_row)
                projected = embedded_by_id.get(internal_id)
                if projected is None:
                    errors.append(f"result {field_name} absent record {internal_id}")
                    continue
                for column, final_value in final_row.items():
                    if column not in projected:
                        errors.append(f"result {field_name} lacks CSV column {column} for {internal_id}")
                        continue
                    if csv_text(projected[column]) != final_value:
                        errors.append(f"result {field_name} content mismatch at {internal_id}:{column}")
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
            check("result_quality_report_exact", json_loads(result["quality_report"]) == quality, "Serialized result quality_report differs")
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
              "method": "Independent reread of actual CSV/JSON source cells and JSON rule locators, final CSV/JSONL, exact unit/QC/primary-key rules, contracts and numeric recomputation paths",
              "coverage_limit": "Cell oracle covers CSV/TSV/TXT/JSON/JSONL and XLSX cells when openpyxl is available; XLSX comparison uses the same disclosed normalization (temporal ISO strings, shortest-round-trip Decimal from openpyxl IEEE doubles). Non-JSON rule documents (CSV/YAML/XLSX rules) are not value-verified, and unverified_* metrics disclose rule values that could not be located. Numeric evidence code is checked for presence/path/value but is not executed by the verifier"}
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"valid": report["valid"], "error_count": len(report["errors"]), "metrics": metrics}, ensure_ascii=False))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
