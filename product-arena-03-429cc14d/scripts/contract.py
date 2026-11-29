#!/usr/bin/env python3
"""Case-contract helpers: standard library only, no case-specific answers."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any


def load_json(path: str | Path, default: Any = None) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    with p.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def save_json(path: str | Path, value: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")


def case_identifier(case: dict[str, Any]) -> str:
    for key in ("case_id", "id", "caseId"):
        value = case.get(key)
        if isinstance(value, (str, int)) and str(value):
            return str(value)
    return "unknown_case"


def _field_name(item: Any) -> str | None:
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for key in ("name", "field", "key", "id"):
            if isinstance(item.get(key), str):
                return item[key]
    return None


def contract_properties(contract: Any) -> dict[str, Any]:
    """Return field specifications without assuming one particular contract notation."""
    if isinstance(contract, list):
        return {name: spec for item in contract if (name := _field_name(item))
                for spec in [item if isinstance(item, dict) else {}]}
    if not isinstance(contract, dict):
        return {}
    for key in ("properties", "fields", "outputs", "required_fields"):
        value = contract.get(key)
        if isinstance(value, dict):
            return value
        if isinstance(value, list):
            props = contract_properties(value)
            if key == "required_fields":
                # Field schemas may be siblings of a required_fields name list.
                props = {name: contract.get(name, spec) if isinstance(contract.get(name), dict) else spec
                         for name, spec in props.items()}
            return props
    ignored = {"$schema", "$id", "title", "description", "type", "required",
               "additionalProperties", "definitions", "$defs", "examples"}
    return {k: v for k, v in contract.items() if k not in ignored}


def required_names(contract: Any, properties: dict[str, Any]) -> set[str]:
    required: set[str] = set()
    if isinstance(contract, dict):
        raw = contract.get("required", [])
        if isinstance(raw, list):
            required.update(x for x in raw if isinstance(x, str))
        raw_fields = contract.get("required_fields", [])
        if isinstance(raw_fields, list):
            required.update(x for x in raw_fields if isinstance(x, str))
        # A list of field descriptors can mark each required field directly.
        for container in (contract, contract.get("fields"), contract.get("outputs")):
            if isinstance(container, list):
                for item in container:
                    name = _field_name(item)
                    if name and isinstance(item, dict) and item.get("required") is True:
                        required.add(name)
    for name, spec in properties.items():
        if isinstance(spec, dict) and spec.get("required") is True:
            required.add(name)
    return required


def blank_value(spec: Any) -> Any:
    if not isinstance(spec, dict):
        return None
    if "default" in spec:
        return copy.deepcopy(spec["default"])
    if isinstance(spec.get("const"), (str, int, float, bool)):
        return copy.deepcopy(spec["const"])
    types = spec.get("type")
    if isinstance(types, list):
        types = next((x for x in types if x != "null"), "null")
    if types == "object" or isinstance(spec.get("properties"), dict):
        return {k: blank_value(v) for k, v in contract_properties(spec).items()}
    if types == "array":
        return []
    if types == "string":
        return ""
    if types == "boolean":
        return False
    return None


def deep_merge(base: Any, patch: Any) -> Any:
    """The agent's draft wins; nested objects retain untouched contract fields."""
    if isinstance(base, dict) and isinstance(patch, dict):
        out = copy.deepcopy(base)
        for key, value in patch.items():
            out[key] = deep_merge(out[key], value) if key in out else copy.deepcopy(value)
        return out
    return copy.deepcopy(patch)


def is_missing(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def validate_contract_value(value: Any, spec: Any, path: str) -> list[str]:
    if not isinstance(spec, dict):
        return []
    errors = []
    types = spec.get("type")
    if isinstance(types, str):
        types = [types]
    if isinstance(types, list) and value is not None:
        checks = {"object": dict, "array": list, "string": str, "boolean": bool}
        valid = False
        for kind in types:
            if kind == "null" and value is None:
                valid = True
            elif kind == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
                valid = True
            elif kind == "integer" and isinstance(value, int) and not isinstance(value, bool):
                valid = True
            elif kind in checks and isinstance(value, checks[kind]):
                if kind != "boolean" or isinstance(value, bool):
                    valid = True
        if not valid:
            errors.append(f"{path}: expected type {types}, got {type(value).__name__}")
            return errors
    if isinstance(spec.get("enum"), list) and value not in spec["enum"]:
        errors.append(f"{path}: value is outside declared enum")
    if isinstance(value, dict):
        nested = contract_properties(spec)
        for name in required_names(spec, nested):
            if is_missing(value.get(name)):
                errors.append(f"{path}.{name}: required field is missing")
        for name, item in value.items():
            if name in nested:
                errors.extend(validate_contract_value(item, nested[name], f"{path}.{name}"))
    if isinstance(value, list) and isinstance(spec.get("items"), dict):
        for index, item in enumerate(value):
            errors.extend(validate_contract_value(item, spec["items"], f"{path}[{index}]"))
    return errors


def set_status(result: dict[str, Any], spec: Any, value: str, field: str = "status") -> None:
    declared_types = spec.get("type") if isinstance(spec, dict) else None
    accepts_string = declared_types in (None, "string") or (
        isinstance(declared_types, list) and "string" in declared_types)
    if isinstance(spec, dict) and not accepts_string:
        result["runtime_status"] = value
        return
    if isinstance(spec, dict) and isinstance(spec.get("enum"), list):
        allowed = spec["enum"]
        # Prefer the exact semantic state. The old ordering converted a clean
        # "complete" into "complete_with_uncertainty" whenever both were allowed.
        groups = (("partial", "incomplete", "failed") if value == "partial" else
                  ("complete_with_uncertainty", "complete", "completed", "success")
                  if value == "complete_with_uncertainty" else
                  ("complete", "completed", "success", "complete_with_uncertainty"))
        selected = next((x for x in groups if x in allowed), None)
        if selected is None:
            result["runtime_status"] = value
            if result.get(field) not in allowed:
                result[field] = None
            return
        result[field] = selected
    else:
        result[field] = value


def update_status(result: dict[str, Any], props: dict[str, Any], value: str) -> None:
    fields = [name for name in ("status", "processing_status") if name in props]
    for field in fields or ["status"]:
        set_status(result, props.get(field), value, field)


def file_record(path: str | Path, output_dir: str | Path) -> dict[str, Any]:
    p = Path(path).resolve()
    root = Path(output_dir).resolve()
    try:
        name = str(p.relative_to(root))
    except ValueError:
        name = str(p)
    digest = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"path": name, "sha256": digest.hexdigest(), "bytes": p.stat().st_size}


def initialise_result(case: dict[str, Any], output_dir: str | Path,
                      uncertainties: list[str] | None = None) -> dict[str, Any]:
    contract = case.get("output_contract", {})
    props = contract_properties(contract)
    result = {name: blank_value(spec) for name, spec in props.items()}
    result["case_id"] = case_identifier(case)
    # Standard provenance keys are additive; contracted field types take precedence.
    update_status(result, props, "partial")
    if "sources" not in result:
        result["sources"] = []
    if isinstance(result.get("uncertainties"), list) or "uncertainties" not in result:
        result["uncertainties"] = list(uncertainties or [])
    elif uncertainties:
        result["processing_uncertainties"] = list(uncertainties)
    if "change_records" not in result:
        result["change_records"] = []
    if "output_files" not in result:
        result["output_files"] = []
    save_json(Path(output_dir) / "result.json", result)
    return result


def finalise_result(case: dict[str, Any], output_dir: str | Path,
                    draft: dict[str, Any] | None = None,
                    sources: list[Any] | None = None,
                    uncertainties: list[Any] | None = None,
                    changes: list[Any] | None = None,
                    audit: dict[str, Any] | None = None) -> dict[str, Any]:
    output = Path(output_dir)
    contract = case.get("output_contract", {})
    props = contract_properties(contract)
    required = required_names(contract, props)
    draft = draft or {}
    if uncertainties is not None:
        uncertainties = [x for x in uncertainties if not (isinstance(x, str) and
                         x.startswith("Missing required output_contract fields:"))]
    current = load_json(output / "result.json", {})
    if not isinstance(current, dict):
        current = {}
    if draft:
        current = deep_merge(current, draft)
    current["case_id"] = case_identifier(case)

    def assign_generated(name: str, value: Any, alternate: str) -> None:
        # A corrective contract draft has priority. Generated values also move to an
        # additive field when their object schema does not fit a contracted array/string type.
        if name in draft or (name in props and validate_contract_value(value, props[name], name)):
            current[alternate] = value
        else:
            current[name] = value

    if sources is not None:
        assign_generated("sources", sources, "source_records")
    if uncertainties is not None:
        assign_generated("uncertainties", uncertainties, "processing_uncertainties")
    if changes is not None:
        assign_generated("change_records", changes, "modification_history")
    files = []
    for p in sorted(output.rglob("*")):
        if p.is_file() and p.name != "result.json" and not p.is_symlink():
            files.append(file_record(p, output))
    assign_generated("output_files", files, "generated_files")

    # Every declared output field is present, even when an honest null/empty is necessary.
    for name, spec in props.items():
        if name not in current:
            current[name] = blank_value(spec)
    missing = sorted(name for name in required if is_missing(current.get(name)))
    fatal = list((audit or {}).get("errors", []))
    if missing:
        fatal.append("Missing required output_contract fields: " + ", ".join(missing))
    for name, spec in props.items():
        fatal.extend(validate_contract_value(current.get(name), spec, name))
    warnings = list((audit or {}).get("warnings", []))
    # A case-specific draft can introduce uncertainties that were absent at apply.
    # Evaluate the effective merged fields rather than only the function argument.
    effective_uncertainties = [current.get(name) for name in
                               ("uncertainties", "processing_uncertainties")]
    if uncertainties is not None:
        effective_uncertainties.append(uncertainties)
    has_uncertainties = any(not is_missing(value) for value in effective_uncertainties)
    computed_status = "partial" if fatal else "complete_with_uncertainty" if warnings or has_uncertainties else "complete"
    update_status(current, props, computed_status)
    # Derived completion errors are replaced on each run so repaired drafts do not retain stale failures.
    if isinstance(current.get("completion_limits"), list) or "completion_limits" not in current:
        current["completion_limits"] = fatal
    else:
        current["processing_errors"] = fatal
    save_json(output / "result.json", current)
    return current
