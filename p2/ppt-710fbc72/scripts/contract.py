#!/usr/bin/env python3
"""Dynamic, closed output-contract handling for presentation adaptation runs."""
from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any


def atomic_json(path: str | Path, value: Any, mode: int = 0o644) -> None:
    """Write JSON atomically; no result update is left only in a work directory."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def case_identifier(case: dict[str, Any]) -> str:
    for key in ("case_id", "caseId", "id"):
        value = case.get(key)
        if isinstance(value, (str, int)) and str(value):
            return str(value)
    raise ValueError("case.json has no non-empty case_id, caseId, or id")


def _schema_properties(contract: Any) -> dict[str, Any] | None:
    if not isinstance(contract, dict):
        return None
    if isinstance(contract.get("properties"), dict):
        return contract["properties"]
    if isinstance(contract.get("fields"), dict):
        return contract["fields"]
    # A direct field -> schema mapping is also common in case contracts.
    ignored = {"description", "title", "type", "required", "additionalProperties", "$schema"}
    direct = {k: v for k, v in contract.items() if k not in ignored}
    if direct and all(isinstance(v, (dict, str)) for v in direct.values()):
        return direct
    return None


def contract_fields(case: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
    """Return field schemas and required names; None means no closed field list."""
    contract = case.get("output_contract")
    if contract is None:
        return None, []
    if isinstance(contract, list):
        fields: dict[str, Any] = {}
        required: list[str] = []
        for item in contract:
            if isinstance(item, str):
                fields[item] = {}
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                fields[item["name"]] = item
                if item.get("required"):
                    required.append(item["name"])
        return fields, required
    props = _schema_properties(contract)
    if props is None:
        return None, []
    required = contract.get("required", []) if isinstance(contract, dict) else []
    if not isinstance(required, list):
        required = []
    return props, [str(x) for x in required]


def _default_for_schema(schema: Any, field: str = "") -> Any:
    if isinstance(schema, str):
        schema = {"type": schema}
    if not isinstance(schema, dict):
        schema = {}
    if "default" in schema:
        return copy.deepcopy(schema["default"])
    if "const" in schema:
        return copy.deepcopy(schema["const"])
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        if field == "status" and "partial" in enum:
            return "partial"
        return copy.deepcopy(enum[0])
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((x for x in kind if x != "null"), "null")
    if kind == "array" or field in {"sources", "uncertainty", "change_records"}:
        return []
    if kind == "object" or isinstance(schema.get("properties"), dict):
        value = {}
        for key, subschema in (schema.get("properties") or {}).items():
            value[key] = _default_for_schema(subschema, key)
        return value
    if kind == "boolean":
        return False
    if kind == "number":
        return 0.0
    if kind == "integer":
        return 0
    if kind == "null":
        return None
    if field == "status":
        return "partial"
    return ""


def initial_result(case: dict[str, Any], sources: list[Any], reason: str) -> dict[str, Any]:
    fields, required = contract_fields(case)
    if fields is None:
        # Used only when the case supplies no closed field list.
        fields = {
            "status": {"type": "string"},
            "artifacts": {"type": "object"},
            "page_records": {"type": "array"},
            "sources": {"type": "array"},
            "uncertainty": {"type": "array"},
            "change_records": {"type": "array"},
        }
        required = list(fields)
    result: dict[str, Any] = {"case_id": case_identifier(case)}
    for name in dict.fromkeys([*required, *fields.keys()]):
        if name in {"case_id", "caseId", "id"}:
            continue
        result[name] = _default_for_schema(fields.get(name), name)
    for name in list(result):
        normalized = name.lower().replace("-", "_")
        if normalized in {"status", "run_status"}:
            result[name] = "partial"
        elif normalized in {"sources", "source_files", "input_sources"}:
            result[name] = copy.deepcopy(sources)
        elif normalized in {"uncertainty", "uncertainties", "limitations"}:
            result[name] = [reason]
    return result


def _assign_typed(schema: Any, current: Any, value: Any) -> Any:
    """Fit known run data to a contract field without introducing sibling keys."""
    if isinstance(schema, str):
        schema = {"type": schema}
    if not isinstance(schema, dict):
        schema = {}
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((x for x in kind if x != "null"), None)
    if kind == "array" or (kind is None and isinstance(current, list)):
        if isinstance(value, list):
            return value
        return [value]
    if kind == "object" or isinstance(schema.get("properties"), dict):
        props = schema.get("properties")
        if isinstance(props, dict) and props:
            out = copy.deepcopy(current) if isinstance(current, dict) else {}
            # Populate only declared properties. Unknown diagnostic keys stay in process files.
            if isinstance(value, dict):
                for key in props:
                    if key in value:
                        out[key] = _assign_typed(props[key], out.get(key), value[key])
            return out
        return value if isinstance(value, dict) else {"value": value}
    if kind == "boolean":
        return bool(value)
    if kind in {"number", "integer"}:
        return value
    if isinstance(value, (dict, list)):
        # Closed string fields commonly hold the primary artifact path, not a JSON blob.
        if isinstance(value, dict):
            for key in ("pptx", "path", "editable_presentation"):
                if key in value:
                    return str(value[key])
            return json.dumps(value, ensure_ascii=False)
        return json.dumps(value, ensure_ascii=False)
    return "" if value is None else str(value)


def populate_result(
    result: dict[str, Any], case: dict[str, Any], *, status: str,
    sources: list[Any], uncertainty: list[str], changes: list[Any],
    artifacts: dict[str, Any], page_records: list[dict[str, Any]],
) -> dict[str, Any]:
    fields, _ = contract_fields(case)
    if fields is None:
        fields = {name: {} for name in result}
    out = copy.deepcopy(result)
    out["case_id"] = case_identifier(case)
    artifact_value = {
        "pptx": artifacts.get("pptx"), "pdf": artifacts.get("pdf"),
        "png": artifacts.get("png", []), "page_records": artifacts.get("page_records"),
        "audit": artifacts.get("audit"), "version_record": artifacts.get("version_record"),
    }
    for name in list(out):
        if name == "case_id":
            continue
        normalized = name.lower().replace("-", "_")
        schema = fields.get(name, {})
        value: Any = out[name]
        if normalized in {"status", "run_status"}:
            value = status
            enum = schema.get("enum") if isinstance(schema, dict) else None
            if isinstance(enum, list) and status not in enum and "partial" in enum:
                value = "partial"
        elif normalized in {"sources", "source_files", "input_sources"}:
            value = sources
        elif normalized in {"uncertainty", "uncertainties", "limitations"}:
            value = uncertainty
        elif normalized in {"change_records", "changes", "changelog"}:
            value = changes
        elif normalized in {"artifacts", "outputs", "output_files", "deliverables"}:
            value = artifact_value
        elif "page" in normalized and ("record" in normalized or "audit" in normalized):
            value = page_records
        elif normalized in {"slides", "slide_records", "evidence_map", "page_evidence"}:
            value = page_records
        elif "png" in normalized or "preview" in normalized:
            value = artifacts.get("png", [])
        elif "pdf" in normalized:
            value = artifacts.get("pdf")
        elif "pptx" in normalized or "presentation" in normalized or "deck" in normalized:
            value = artifacts.get("pptx")
        elif "evidence" in normalized:
            value = page_records
        out[name] = _assign_typed(schema, out[name], value)
    return out
