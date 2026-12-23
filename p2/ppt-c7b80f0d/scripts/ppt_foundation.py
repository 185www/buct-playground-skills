#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Material indexing and output-contract-safe result foundation.

Python 3 CLI (no dependency installation is performed).  Typical formal-run commands:

  python3 ppt_foundation.py inspect \
      --input /input --work /app/work --output /app/output
  python3 ppt_foundation.py init-result \
      --input /input --work /app/work --output /app/output
  python3 ppt_foundation.py finalize \
      --input /input --work /app/work --output /app/output \
      --payload /app/work/result_content.json
  python3 ppt_foundation.py validate-result \
      --input /input --work /app/work --output /app/output --final
  python3 ppt_foundation.py stage-output \
      --input /input --work /app/work --output /app/output

``inspect`` calls the same initialization routine as ``init-result`` before
extracting source text.  PDF pages and XML passages are written below
WORK/sources/; PPTX and POTX files are indexed only.  ``finalize`` expects a
flat JSON object whose keys are contract fields (including, when declared,
fields such as presentation, evidence_map, notes, pdf, png, and version).
It does not supply scientific or presentation content itself.  Finalization also
requires real in-output artifacts, a current successful/partial deck audit,
matching artifact/page hashes, nonempty change records and uncertainty for a
partial result.  Complete is rejected unless the current audit is complete.

The original case.json output_contract is snapshotted verbatim in
WORK/output-contract.json.  Result fields are projected through the contract,
including nested closed objects.  Runtime status is always retained in
WORK/run-status.json when a closed contract cannot represent it.  All JSON and
JSONL writes use a temporary file in the destination directory followed by
os.replace.  Encrypted PDFs are reported and skipped; no decryption is tried.
"""

import argparse
import copy
import datetime as _datetime
import hashlib
import importlib
import importlib.metadata
import json
import mimetypes
import os
from pathlib import Path
import platform
import re
import sys
import tempfile
from contextlib import contextmanager


SCRIPT_VERSION = "1.1.0"
RUNTIME_KEYS = ("case_id", "status", "sources", "uncertainty", "change_records")
ADDITIVE_KEYS = {"sources", "uncertainty", "change_records"}
PARAGRAPH_TAGS = {"p", "para", "paragraph"}
MAX_REPORTED_ERRORS = 30


class FoundationError(Exception):
    """An input, contract, extraction, or validation error."""


def utc_now():
    return _datetime.datetime.now(_datetime.timezone.utc).isoformat()


def _reject_json_constant(value):
    raise ValueError("non-standard JSON constant: %s" % value)


def read_json(path):
    path = Path(path)
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle, parse_constant=_reject_json_constant)
    except FileNotFoundError:
        raise FoundationError("required JSON file not found: %s" % path)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise FoundationError("cannot read JSON %s: %s: %s" %
                              (path, type(exc).__name__, exc)) from exc


def read_json_object(path, label):
    value = read_json(path)
    if not isinstance(value, dict):
        raise FoundationError("%s must contain a JSON object: %s" % (label, path))
    return value


@contextmanager
def atomic_text_stream(path):
    """Write a text stream atomically, with the temp file beside its target."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        dir=str(path.parent), prefix=".%s." % path.name, suffix=".tmp"
    )
    committed = False
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            yield handle
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, str(path))
        committed = True
    finally:
        if not committed:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass


def atomic_write_text(path, text):
    with atomic_text_stream(path) as handle:
        handle.write(text)


def atomic_write_json(path, value):
    with atomic_text_stream(path) as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2,
                  allow_nan=False)
        handle.write("\n")


def write_json_line(handle, value):
    handle.write(json.dumps(value, ensure_ascii=False, allow_nan=False,
                            separators=(",", ":")))
    handle.write("\n")


def sha256_file(path):
    digest = hashlib.sha256()
    try:
        with Path(path).open("rb") as handle:
            while True:
                block = handle.read(1024 * 1024)
                if not block:
                    break
                digest.update(block)
    except OSError as exc:
        raise FoundationError("cannot hash %s: %s: %s" %
                              (path, type(exc).__name__, exc)) from exc
    return digest.hexdigest()


def deep_merge(left, right):
    """Recursively merge objects; arrays and scalars from right replace left."""
    if isinstance(left, dict) and isinstance(right, dict):
        merged = copy.deepcopy(left)
        for key, value in right.items():
            if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
                merged[key] = deep_merge(merged[key], value)
            else:
                merged[key] = copy.deepcopy(value)
        return merged
    return copy.deepcopy(right)


def json_identity(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def append_unique(left, right):
    result = copy.deepcopy(left)
    seen = set()
    for item in result:
        try:
            seen.add(json_identity(item))
        except (TypeError, ValueError):
            pass
    for item in right:
        try:
            identity = json_identity(item)
            if identity in seen:
                continue
            seen.add(identity)
        except (TypeError, ValueError):
            pass
        result.append(copy.deepcopy(item))
    return result


def load_run_status(work):
    path = Path(work) / "run-status.json"
    if not path.exists():
        return {}
    value = read_json_object(path, "run status")
    return value


def update_run_status(work, updates):
    path = Path(work) / "run-status.json"
    state = load_run_status(work)
    state = deep_merge(state, updates)
    state["updated_at"] = utc_now()
    atomic_write_json(path, state)
    return state


def _required_list(value, origin):
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise FoundationError("%s required must be a string array" % origin)
    return list(dict.fromkeys(value))


def normalize_contract(raw):
    """Return an object-schema view without altering the raw contract snapshot.

    Supported inputs are ordinary JSON-Schema-style object schemas and the
    common {fields: {...}|[...], required: [...], additionalProperties: false}
    representation.  A field definition may itself set required: true.
    """
    if not isinstance(raw, dict):
        raise FoundationError("output_contract must be a JSON object")

    # Some producers wrap the actual schema but retain the same output_contract.
    if "fields" not in raw and "properties" not in raw:
        for wrapper in ("json_schema", "result_schema", "schema"):
            if isinstance(raw.get(wrapper), dict):
                return normalize_contract(raw[wrapper])

    if "properties" in raw or "fields" not in raw:
        schema = copy.deepcopy(raw)
        if "properties" in schema and not isinstance(schema["properties"], dict):
            raise FoundationError("output_contract properties must be an object")
        schema.setdefault("type", "object")
        schema["required"] = _required_list(schema.get("required"), "output_contract")
        return schema

    fields = raw["fields"]
    properties = {}
    required = _required_list(raw.get("required"), "output_contract")

    def add_field(name, definition):
        if not isinstance(name, str) or not name:
            raise FoundationError("every output_contract field needs a non-empty name")
        if isinstance(definition, str):
            field_schema = {"type": definition}
        elif definition is None:
            field_schema = {}
        elif isinstance(definition, dict):
            field_schema = copy.deepcopy(definition)
            if isinstance(field_schema.get("schema"), dict):
                nested = copy.deepcopy(field_schema.pop("schema"))
                for key, value in field_schema.items():
                    if key not in {"name", "key", "id"}:
                        nested.setdefault(key, value)
                field_schema = nested
        else:
            raise FoundationError("field %s definition must be an object or type string" % name)
        field_required = field_schema.pop("required", False)
        if field_required is True and name not in required:
            required.append(name)
        properties[name] = field_schema

    if isinstance(fields, dict):
        for name, definition in fields.items():
            add_field(name, definition)
    elif isinstance(fields, list):
        for entry in fields:
            if isinstance(entry, str):
                add_field(entry, {})
            elif isinstance(entry, dict):
                name = entry.get("name", entry.get("key", entry.get("id")))
                definition = {k: v for k, v in entry.items()
                              if k not in {"name", "key", "id"}}
                add_field(name, definition)
            else:
                raise FoundationError("output_contract fields list entries must be objects or strings")
    else:
        raise FoundationError("output_contract fields must be an object or array")

    schema = {"type": "object", "properties": properties, "required": required}
    for key in ("$defs", "definitions", "$schema", "title", "description"):
        if key in raw:
            schema[key] = copy.deepcopy(raw[key])
    if "additionalProperties" in raw:
        schema["additionalProperties"] = copy.deepcopy(raw["additionalProperties"])
    elif "additional_properties" in raw:
        schema["additionalProperties"] = copy.deepcopy(raw["additional_properties"])
    elif raw.get("closed") is True:
        schema["additionalProperties"] = False
    return schema


def resolve_ref(schema, root, depth=0):
    if depth > 100:
        raise FoundationError("schema reference nesting exceeds 100")
    if not isinstance(schema, dict):
        return {}
    reference = schema.get("$ref")
    if reference is None:
        return schema
    if not isinstance(reference, str) or not reference.startswith("#/"):
        raise FoundationError("only local JSON-schema $ref values are supported: %r" % reference)
    target = root
    for token in reference[2:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        if not isinstance(target, dict) or token not in target:
            raise FoundationError("unresolvable schema reference: %s" % reference)
        target = target[token]
    if not isinstance(target, dict):
        raise FoundationError("schema reference does not identify an object: %s" % reference)
    merged = copy.deepcopy(target)
    for key, value in schema.items():
        if key != "$ref":
            merged[key] = copy.deepcopy(value)
    return resolve_ref(merged, root, depth + 1)


def schema_types(schema):
    schema_type = schema.get("type")
    if isinstance(schema_type, str):
        return [schema_type]
    if isinstance(schema_type, list):
        return [x for x in schema_type if isinstance(x, str)]
    if "properties" in schema or "required" in schema or "additionalProperties" in schema:
        return ["object"]
    if "items" in schema or "prefixItems" in schema:
        return ["array"]
    return []


def value_matches_type(value, expected):
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    if expected == "integer":
        return ((isinstance(value, int) and not isinstance(value, bool)) or
                (isinstance(value, float) and value.is_integer()))
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    # Unknown schema types are left to a fuller external JSON Schema validator.
    return True


def value_matches_schema_type(value, schema):
    types = schema_types(schema)
    return not types or any(value_matches_type(value, item) for item in types)


def default_for_schema(schema, root, depth=0):
    """Construct honest empty/default values, recursively for required objects."""
    if depth > 100:
        raise FoundationError("recursive schema default construction exceeds 100 levels")
    schema = resolve_ref(schema, root)
    if "default" in schema:
        return copy.deepcopy(schema["default"])
    if "const" in schema:
        return copy.deepcopy(schema["const"])
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        return copy.deepcopy(schema["enum"][0])

    for union_key in ("anyOf", "oneOf"):
        branches = schema.get(union_key)
        if isinstance(branches, list) and branches:
            null_branch = next((b for b in branches
                                if isinstance(b, dict) and "null" in schema_types(b)), None)
            return default_for_schema(null_branch or branches[0], root, depth + 1)

    if isinstance(schema.get("allOf"), list):
        combined = None
        for branch in schema["allOf"]:
            value = default_for_schema(branch, root, depth + 1)
            if combined is None:
                combined = value
            elif isinstance(combined, dict) and isinstance(value, dict):
                combined = deep_merge(combined, value)
        if combined is not None:
            return combined

    types = schema_types(schema)
    if not types:
        return None
    if "null" in types:
        return None
    primary = types[0]
    if primary == "object":
        result = {}
        properties = schema.get("properties", {})
        if not isinstance(properties, dict):
            properties = {}
        required = _required_list(schema.get("required"), "object schema")
        for name, subschema in properties.items():
            if not isinstance(subschema, dict):
                subschema = {}
            if name in required or "default" in subschema or "const" in subschema:
                result[name] = default_for_schema(subschema, root, depth + 1)
        if schema.get("additionalProperties") is not False:
            for name in required:
                if name not in result and name not in properties:
                    result[name] = None
        return result
    if primary == "array":
        return []
    if primary == "string":
        return ""
    if primary in {"number", "integer"}:
        return 0
    if primary == "boolean":
        return False
    return None


def allows_key(schema, key):
    properties = schema.get("properties", {})
    if isinstance(properties, dict) and key in properties:
        return True
    return schema.get("additionalProperties") is not False


def key_schema(schema, key, root):
    schema = resolve_ref(schema, root)
    properties = schema.get("properties", {})
    if isinstance(properties, dict) and key in properties:
        value = properties[key]
        return value if isinstance(value, dict) else {}
    additional = schema.get("additionalProperties")
    return additional if isinstance(additional, dict) else {}


def choose_partial_status(schema, root):
    schema = resolve_ref(schema, root)
    candidates = ("partial", "in_progress", "running")
    if isinstance(schema.get("enum"), list):
        for candidate in candidates:
            if candidate in schema["enum"]:
                return candidate
        return default_for_schema(schema, root)
    if "const" in schema:
        return copy.deepcopy(schema["const"])
    types = schema_types(schema)
    if not types or "string" in types:
        return "partial"
    return default_for_schema(schema, root)


def adapt_runtime_value(name, value, schema, root):
    """Adapt deterministic source/uncertainty data to common declared shapes."""
    schema = resolve_ref(schema, root)
    types = schema_types(schema)
    if name == "status":
        return choose_partial_status(schema, root)
    if name == "sources":
        records = value if isinstance(value, list) else []
        if not types or "array" in types:
            item_schema = schema.get("items", {})
            if not isinstance(item_schema, dict):
                item_schema = {}
            item_types = schema_types(resolve_ref(item_schema, root)) if item_schema else []
            if "string" in item_types:
                return [item.get("path", item.get("source_id", ""))
                        if isinstance(item, dict) else str(item) for item in records]
            if "object" in item_types:
                return [item if isinstance(item, dict) else {"path": str(item)}
                        for item in records]
            return copy.deepcopy(records)
        if "string" in types:
            paths = [item.get("path", "") if isinstance(item, dict) else str(item)
                     for item in records]
            return "\n".join(paths)
        return default_for_schema(schema, root)
    if name == "uncertainty":
        messages = value if isinstance(value, list) else ([value] if value else [])
        if not types or "array" in types:
            item_schema = schema.get("items", {})
            if not isinstance(item_schema, dict):
                item_schema = {}
            item_types = schema_types(resolve_ref(item_schema, root)) if item_schema else []
            if "object" in item_types:
                return [item if isinstance(item, dict) else {"message": str(item)}
                        for item in messages]
            if "string" in item_types or not item_types:
                return [item if isinstance(item, str) else json_identity(item)
                        for item in messages]
            return copy.deepcopy(messages)
        if "string" in types:
            return "\n".join(item if isinstance(item, str) else json_identity(item)
                             for item in messages)
        return default_for_schema(schema, root)
    return copy.deepcopy(value)


def project_value(value, schema, root, path="$", dropped=None, depth=0):
    """Project a value through properties/items/additionalProperties recursively."""
    if dropped is None:
        dropped = []
    if depth > 100:
        raise FoundationError("schema projection nesting exceeds 100 at %s" % path)
    schema = resolve_ref(schema, root)

    for union_key in ("anyOf", "oneOf"):
        branches = schema.get(union_key)
        if isinstance(branches, list) and branches:
            for branch in branches:
                if isinstance(branch, dict) and value_matches_schema_type(value, resolve_ref(branch, root)):
                    return project_value(value, branch, root, path, dropped, depth + 1)

    if isinstance(schema.get("allOf"), list):
        projected = copy.deepcopy(value)
        for branch in schema["allOf"]:
            if isinstance(branch, dict):
                projected = project_value(projected, branch, root, path, dropped, depth + 1)
        return projected

    types = schema_types(schema)
    if isinstance(value, dict) and (not types or "object" in types):
        default = default_for_schema(schema, root, depth + 1)
        combined = deep_merge(default, value) if isinstance(default, dict) else copy.deepcopy(value)
        properties = schema.get("properties", {})
        if not isinstance(properties, dict):
            properties = {}
        additional = schema.get("additionalProperties")
        result = {}
        for key, item in combined.items():
            child_path = "%s.%s" % (path, key)
            if key in properties:
                subschema = properties[key] if isinstance(properties[key], dict) else {}
                result[key] = project_value(item, subschema, root, child_path, dropped, depth + 1)
            elif additional is False:
                dropped.append(child_path)
            elif isinstance(additional, dict):
                result[key] = project_value(item, additional, root, child_path, dropped, depth + 1)
            else:
                result[key] = copy.deepcopy(item)
        return result

    if isinstance(value, list) and (not types or "array" in types):
        prefix = schema.get("prefixItems", [])
        items = schema.get("items")
        result = []
        for index, item in enumerate(value):
            subschema = None
            if isinstance(prefix, list) and index < len(prefix):
                subschema = prefix[index]
            elif isinstance(items, dict):
                subschema = items
            if isinstance(subschema, dict):
                result.append(project_value(item, subschema, root, "%s[%d]" % (path, index),
                                            dropped, depth + 1))
            else:
                result.append(copy.deepcopy(item))
        return result

    return copy.deepcopy(value)


def prepare_case(input_dir, work, snapshot=True):
    """Read exact case_id and original output_contract, or record blocked and fail."""
    input_dir = Path(input_dir)
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    case_path = input_dir / "case.json"
    try:
        case = read_json_object(case_path, "case.json")
    except FoundationError as exc:
        update_run_status(work, {"status": "blocked", "errors": [str(exc)]})
        raise

    errors = []
    case_id = case.get("case_id")
    if "case_id" not in case or case_id is None or case_id == "":
        errors.append("case.json is missing a non-empty case_id")
    if "output_contract" not in case:
        errors.append("case.json is missing output_contract")
        raw_contract = None
    else:
        raw_contract = case["output_contract"]
        snapshot_path = work / "output-contract.json"
        if snapshot:
            try:
                atomic_write_json(snapshot_path, raw_contract)
            except (OSError, TypeError, ValueError) as exc:
                errors.append("cannot snapshot output_contract: %s: %s" %
                              (type(exc).__name__, exc))
        elif snapshot_path.exists():
            # Finalization and validation use the frozen original, not a
            # silently changed contract in a later copy of case.json.
            try:
                raw_contract = read_json(snapshot_path)
            except FoundationError as exc:
                errors.append(str(exc))
    if errors:
        update_run_status(work, {
            "case_id": case_id,
            "status": "blocked",
            "errors": errors,
            "case_path": str(case_path),
        })
        raise FoundationError("; ".join(errors))
    try:
        schema = normalize_contract(raw_contract)
        # Resolve the root once so malformed required declarations fail early.
        if schema_types(schema) and "object" not in schema_types(schema) and "null" not in schema_types(schema):
            raise FoundationError("output contract root must allow an object result")
    except FoundationError as exc:
        update_run_status(work, {
            "case_id": case_id,
            "status": "blocked",
            "errors": [str(exc)],
            "case_path": str(case_path),
        })
        raise
    return {
        "case": case,
        "case_id": case_id,
        "raw_contract": raw_contract,
        "schema": schema,
        "input": input_dir,
        "work": work,
    }


def existing_result(output_dir):
    path = Path(output_dir) / "result.json"
    if not path.exists():
        return {}
    return read_json_object(path, "existing result.json")


def same_json_value(left, right):
    # bool == 1 in Python, but those are different JSON values for an identifier.
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    if isinstance(left, (int, float)) and not isinstance(left, bool):
        return type(left) is type(right) and left == right
    return type(left) is type(right) and left == right


def runtime_seed(context, state, existing=None):
    schema = context["schema"]
    root = schema
    existing = existing or {}
    seed = {}
    values = {
        "case_id": context["case_id"],
        "status": state.get("status", "partial"),
        "sources": state.get("sources", existing.get("sources", [])),
        "uncertainty": state.get("uncertainty", existing.get("uncertainty", [])),
        "change_records": state.get("change_records", existing.get("change_records", [])),
    }
    for name in RUNTIME_KEYS:
        if not allows_key(schema, name):
            continue
        subschema = key_schema(schema, name, root)
        if name == "case_id":
            value = context["case_id"]
        elif name == "status" and not existing.get("status"):
            value = choose_partial_status(subschema, root)
        elif name in {"sources", "uncertainty"}:
            value = adapt_runtime_value(name, values[name], subschema, root)
        else:
            value = copy.deepcopy(values[name])
        seed[name] = value
    return seed


def initialize_result(input_dir, work, output_dir):
    context = prepare_case(input_dir, work, snapshot=True)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    work = Path(work)
    result_path = output_dir / "result.json"
    existing = existing_result(output_dir)
    state = load_run_status(work)
    seed = runtime_seed(context, state, existing)
    combined = copy.deepcopy(existing)
    for key, value in seed.items():
        if key == "case_id" or key not in combined or combined[key] in (None, ""):
            combined[key] = value
        elif key == "sources" and not combined[key] and value:
            combined[key] = value
    dropped = []
    projected = project_value(combined, context["schema"], context["schema"], dropped=dropped)
    if not isinstance(projected, dict):
        raise FoundationError("projected initial result is not an object")
    atomic_write_json(result_path, projected)
    errors = validate_data(projected, context["schema"], context["schema"])
    errors.extend(validate_case_id(projected, context))
    canonical_status = state.get("status", "partial") if existing else "partial"
    updates = {
        "case_id": context["case_id"],
        "status": canonical_status,
        "result_status": projected.get("status"),
        "sources": state.get("sources", projected.get("sources", [])),
        "uncertainty": state.get("uncertainty", projected.get("uncertainty", [])),
        "change_records": state.get("change_records", projected.get("change_records", [])),
        "result_path": str(result_path),
        "output_contract_snapshot": str(work / "output-contract.json"),
        "last_operation": {"name": "init-result", "at": utc_now()},
    }
    if dropped:
        updates["projected_out_keys"] = sorted(set(dropped))
    if errors:
        updates["result_validation_errors"] = errors
    else:
        updates["result_validation_errors"] = []
    update_run_status(work, updates)
    return context, projected, errors


def validate_data(value, schema, root, path="$", depth=0):
    """Validate required keys, closed objects, enums/const, and basic JSON types."""
    if depth > 100:
        return ["%s: validation nesting exceeds 100" % path]
    errors = []
    schema = resolve_ref(schema, root)

    for union_key in ("anyOf", "oneOf"):
        branches = schema.get(union_key)
        if isinstance(branches, list) and branches:
            branch_errors = [validate_data(value, branch, root, path, depth + 1)
                             for branch in branches if isinstance(branch, dict)]
            successes = branch_errors.count([])
            if (union_key == "anyOf" and successes < 1) or (union_key == "oneOf" and successes != 1):
                errors.append("%s: value does not satisfy %s" % (path, union_key))
            return errors

    if isinstance(schema.get("allOf"), list):
        for branch in schema["allOf"]:
            if isinstance(branch, dict):
                errors.extend(validate_data(value, branch, root, path, depth + 1))

    types = schema_types(schema)
    if types and not value_matches_schema_type(value, schema):
        errors.append("%s: expected type %s, got %s" %
                      (path, "/".join(types), type(value).__name__))
        return errors
    if "const" in schema and not same_json_value(value, schema["const"]):
        errors.append("%s: value does not equal const" % path)
    if isinstance(schema.get("enum"), list):
        if not any(same_json_value(value, option) for option in schema["enum"]):
            errors.append("%s: value is not in enum" % path)

    if isinstance(value, dict):
        required = _required_list(schema.get("required"), path)
        for key in required:
            if key not in value:
                errors.append("%s: missing required key %s" % (path, key))
        properties = schema.get("properties", {})
        if not isinstance(properties, dict):
            properties = {}
        additional = schema.get("additionalProperties")
        for key, item in value.items():
            child_path = "%s.%s" % (path, key)
            if key in properties:
                subschema = properties[key] if isinstance(properties[key], dict) else {}
                errors.extend(validate_data(item, subschema, root, child_path, depth + 1))
            elif additional is False:
                errors.append("%s: additionalProperties=false forbids key %s" % (path, key))
            elif isinstance(additional, dict):
                errors.extend(validate_data(item, additional, root, child_path, depth + 1))

    if isinstance(value, list):
        prefix = schema.get("prefixItems", [])
        items = schema.get("items")
        for index, item in enumerate(value):
            subschema = None
            if isinstance(prefix, list) and index < len(prefix):
                subschema = prefix[index]
            elif isinstance(items, dict):
                subschema = items
            if isinstance(subschema, dict):
                errors.extend(validate_data(item, subschema, root,
                                            "%s[%d]" % (path, index), depth + 1))
    return errors


def validate_case_id(result, context):
    schema = context["schema"]
    if not allows_key(schema, "case_id"):
        return []
    if "case_id" not in result:
        return ["$: missing required runtime key case_id"]
    if not same_json_value(result["case_id"], context["case_id"]):
        return ["$.case_id: expected %r, got %r" %
                (context["case_id"], result["case_id"])]
    return []


def collect_validation_errors(result, context):
    errors = validate_data(result, context["schema"], context["schema"])
    errors.extend(validate_case_id(result, context))
    return errors


def validate_final_result(result, context, output_dir, work_dir):
    """Validate real, current deliverables rather than schema-shaped empty paths."""
    errors = []
    schema = context["schema"]
    output_root = Path(output_dir).resolve()
    work_root = Path(work_dir).resolve()
    resolved_files = {}

    def check_file(field, suffix):
        if not allows_key(schema, field):
            return
        value = result.get(field)
        if not isinstance(value, str) or not value.strip():
            errors.append("$.%s: final result requires a non-empty artifact path" % field)
            return
        candidate = Path(value)
        resolved = (output_root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
        try:
            resolved.relative_to(output_root)
        except ValueError:
            errors.append("$.%s: artifact resolves outside the output directory: %s" % (field, value))
            return
        if not resolved.is_file():
            errors.append("$.%s: artifact is not an existing file: %s" % (field, value))
            return
        if suffix and resolved.suffix.lower() != suffix:
            errors.append("$.%s: expected %s artifact, got %s" % (field, suffix, resolved.suffix))
            return
        resolved_files[field] = resolved

    for field, suffix in (("presentation", ".pptx"), ("evidence_map", ".json"),
                          ("speaker_notes", ".md"), ("pdf", ".pdf"),
                          ("render_version_record", ".json")):
        check_file(field, suffix)

    preview_files = []
    if allows_key(schema, "png_previews"):
        previews = result.get("png_previews")
        if not isinstance(previews, list) or not previews:
            errors.append("$.png_previews: final result requires a non-empty page-preview array")
            previews = []
        for index, value in enumerate(previews):
            if not isinstance(value, str) or not value.strip():
                errors.append("$.png_previews[%d]: preview path must be a non-empty string" % index)
                continue
            candidate = Path(value)
            resolved = (output_root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
            try:
                resolved.relative_to(output_root)
            except ValueError:
                errors.append("$.png_previews[%d]: preview resolves outside output" % index)
                continue
            if not resolved.is_file() or resolved.suffix.lower() != ".png":
                errors.append("$.png_previews[%d]: preview is not an existing PNG file" % index)
                continue
            preview_files.append(resolved)
        if len({str(path) for path in preview_files}) != len(preview_files):
            errors.append("$.png_previews: duplicate preview files are not allowed")

    audit_path = work_root / "deck-audit.json"
    audit = None
    if not audit_path.is_file():
        errors.append("finalization requires work/deck-audit.json from the current full audit")
    else:
        try:
            audit = read_json_object(audit_path, "deck audit")
            if audit.get("status") not in ("partial", "complete") or audit.get("errors"):
                errors.append("deck audit is failed or contains errors; finalization is blocked")
            if audit.get("case_id") != context["case_id"]:
                errors.append("deck audit case_id does not match case.json")
        except FoundationError as exc:
            errors.append(str(exc))

    status = result.get("status", "partial")
    if status == "partial" and allows_key(schema, "uncertainty") and not result.get("uncertainty"):
        errors.append("$.uncertainty: partial final result must identify its remaining limitations")
    if status == "complete" and (not audit or audit.get("status") != "complete"):
        errors.append("$.status: complete requires a complete current deck audit")
    if allows_key(schema, "change_records") and not result.get("change_records"):
        errors.append("$.change_records: final result requires actual starting-deck/artifact change records")

    if audit and not errors:
        export = audit.get("render", {}).get("export_manifest", {})
        expected_hashes = {
            "presentation": audit.get("pptx_sha256"),
            "pdf": export.get("pdf_sha256"),
            "evidence_map": audit.get("early_artifacts", {}).get("files", {}).get("evidence_map", {}).get("sha256"),
            "speaker_notes": audit.get("early_artifacts", {}).get("files", {}).get("speaker_notes", {}).get("sha256"),
        }
        for field, expected in expected_hashes.items():
            if field in resolved_files and expected and sha256_file(resolved_files[field]) != expected:
                errors.append("$.%s: artifact hash differs from the current deck audit" % field)
        expected_pngs = audit.get("render", {}).get("pngs", [])
        page_count = audit.get("render", {}).get("page_count")
        if allows_key(schema, "png_previews") and page_count is not None and len(preview_files) != page_count:
            errors.append("$.png_previews: expected %d pages, got %d" % (page_count, len(preview_files)))
        if allows_key(schema, "png_previews") and preview_files and len(preview_files) == len(expected_pngs):
            for index, (path, record) in enumerate(zip(preview_files, expected_pngs)):
                if record.get("sha256") and sha256_file(path) != record["sha256"]:
                    errors.append("$.png_previews[%d]: PNG hash differs from the current deck audit" % index)
    return errors


def _validation_message(errors):
    shown = errors[:MAX_REPORTED_ERRORS]
    suffix = "" if len(errors) <= len(shown) else "; ... %d more" % (len(errors) - len(shown))
    return ("result validation failed (%d errors): %s%s" %
            (len(errors), "; ".join(shown), suffix))


def file_type(path):
    suffix = path.suffix.lower()
    known = {
        ".pdf": "pdf", ".xml": "xml", ".tei": "xml",
        ".pptx": "pptx", ".potx": "potx", ".json": "json",
        ".jsonl": "jsonl", ".md": "markdown", ".txt": "text",
        ".csv": "csv", ".tsv": "tsv", ".tex": "latex",
        ".html": "html", ".htm": "html", ".png": "png",
        ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif",
    }
    if suffix in known:
        return known[suffix]
    mime, _ = mimetypes.guess_type(str(path))
    return mime or "other"


def source_id_for(relative_path):
    return "src_" + hashlib.sha256(relative_path.encode("utf-8")).hexdigest()[:24]


def concise_source(record):
    keys = (
        "source_id", "path", "bytes", "sha256", "type", "status",
        "page_count", "encrypted", "pages_extracted", "pages_failed",
        "passage_count", "extraction_error", "xml_parser",
    )
    return {key: copy.deepcopy(record[key]) for key in keys if key in record}


def tool_versions():
    versions = {
        "script": {"name": "ppt_foundation.py", "version": SCRIPT_VERSION},
        "python": {"version": platform.python_version(), "implementation": platform.python_implementation()},
        "platform": {"system": platform.system(), "release": platform.release()},
        "stdlib_elementtree": {"version": platform.python_version()},
    }
    for module_name, distribution in (("pypdf", "pypdf"), ("lxml", "lxml")):
        try:
            module = importlib.import_module(module_name)
            try:
                version = importlib.metadata.version(distribution)
            except importlib.metadata.PackageNotFoundError:
                version = getattr(module, "__version__", None)
            versions[module_name] = {"available": True, "version": version}
        except Exception as exc:
            versions[module_name] = {
                "available": False,
                "version": None,
                "error": "%s: %s" % (type(exc).__name__, exc),
            }
    return versions


def extract_pdf(path, source_dir, source_id):
    """Extract each physical page; never call decrypt or accept a password."""
    source_dir.mkdir(parents=True, exist_ok=True)
    pages_path = source_dir / "pages.jsonl"
    fulltext_path = source_dir / "fulltext.txt"
    info = {
        "encrypted": None,
        "page_count": None,
        "pages_extracted": 0,
        "pages_failed": 0,
        "pages_path": str(pages_path),
        "fulltext_path": str(fulltext_path),
    }
    try:
        pypdf = importlib.import_module("pypdf")
        reader = pypdf.PdfReader(str(path), strict=False)
        info["encrypted"] = bool(reader.is_encrypted)
    except Exception as exc:
        info["status"] = "extraction_failed"
        info["extraction_error"] = "%s: %s" % (type(exc).__name__, exc)
        atomic_write_text(pages_path, "")
        atomic_write_text(fulltext_path, "")
        return info

    if info["encrypted"]:
        # Page count is metadata only when the library exposes it.  No decrypt(),
        # empty-password attempt, page read, or other password bypass is made.
        try:
            info["page_count"] = len(reader.pages)
        except Exception as exc:
            info["page_count_error"] = "%s: %s" % (type(exc).__name__, exc)
        info["status"] = "encrypted_skipped"
        info["extraction_error"] = "encrypted PDF; no password or decryption attempted"
        atomic_write_text(pages_path, "")
        atomic_write_text(fulltext_path, "")
        return info

    try:
        info["page_count"] = len(reader.pages)
    except Exception as exc:
        info["status"] = "extraction_failed"
        info["extraction_error"] = "%s: %s" % (type(exc).__name__, exc)
        atomic_write_text(pages_path, "")
        atomic_write_text(fulltext_path, "")
        return info

    with atomic_text_stream(pages_path) as pages_handle, atomic_text_stream(fulltext_path) as fulltext_handle:
        for index in range(info["page_count"]):
            physical_page = index + 1
            text = ""
            error = None
            try:
                extracted = reader.pages[index].extract_text()
                text = extracted if isinstance(extracted, str) else ""
                info["pages_extracted"] += 1
            except Exception as exc:
                error = "%s: %s" % (type(exc).__name__, exc)
                info["pages_failed"] += 1
            page_record = {
                "source_id": source_id,
                "physical_page": physical_page,
                "text": text,
                "status": "failed" if error else "ok",
            }
            if error:
                page_record["extraction_error"] = error
            write_json_line(pages_handle, page_record)
            fulltext_handle.write("===== PHYSICAL PAGE %d =====\n" % physical_page)
            fulltext_handle.write(text)
            fulltext_handle.write("\n\n")
    info["status"] = "partial" if info["pages_failed"] else "extracted"
    if info["pages_failed"]:
        info["extraction_error"] = "%d physical page(s) failed; see pages.jsonl" % info["pages_failed"]
    return info


def local_tag(tag):
    if not isinstance(tag, str):
        return "node"
    if tag.startswith("{") and "}" in tag:
        return tag.split("}", 1)[1]
    if ":" in tag:
        return tag.rsplit(":", 1)[-1]
    return tag


def iter_xml_paths(root):
    """Yield elements with XPath-like local tags and same-tag sibling indices."""
    def walk(element, path):
        yield element, path
        counts = {}
        for child in list(element):
            tag = child.tag
            counts[tag] = counts.get(tag, 0) + 1
            child_path = "%s/%s[%d]" % (path, local_tag(tag), counts[tag])
            for pair in walk(child, child_path):
                yield pair
    root_path = "/%s[1]" % local_tag(root.tag)
    for pair in walk(root, root_path):
        yield pair


def normalize_xml_text(element):
    try:
        raw = "".join(element.itertext())
    except (AttributeError, TypeError):
        raw = element.text or ""
    return re.sub(r"\s+", " ", raw).strip()


def extract_xml(path, source_dir, source_id):
    source_dir.mkdir(parents=True, exist_ok=True)
    passages_path = source_dir / "passages.jsonl"
    info = {"passage_count": 0, "passages_path": str(passages_path)}
    try:
        try:
            etree = importlib.import_module("lxml.etree")
            parser = etree.XMLParser(resolve_entities=False, no_network=True,
                                     recover=False, huge_tree=False)
            root = etree.parse(str(path), parser).getroot()
            backend = "lxml.etree"
        except ImportError:
            etree = importlib.import_module("xml.etree.ElementTree")
            root = etree.parse(str(path)).getroot()
            backend = "xml.etree.ElementTree"
        info["xml_parser"] = backend
    except Exception as exc:
        info["status"] = "extraction_failed"
        info["extraction_error"] = "%s: %s" % (type(exc).__name__, exc)
        atomic_write_text(passages_path, "")
        return info

    elements = list(iter_xml_paths(root))
    paragraphs = [(element, xml_path) for element, xml_path in elements
                  if local_tag(element.tag).lower() in PARAGRAPH_TAGS]
    selected = paragraphs
    passage_kind = "paragraph"
    if not paragraphs:
        # Generic XML has no universal paragraph element.  Preserve non-empty
        # leaf text rather than duplicating the same text at every ancestor.
        selected = [(element, xml_path) for element, xml_path in elements
                    if len(list(element)) == 0 and normalize_xml_text(element)]
        passage_kind = "text-element"

    with atomic_text_stream(passages_path) as handle:
        for number, (element, xml_path) in enumerate(selected, 1):
            write_json_line(handle, {
                "source_id": source_id,
                "passage": number,
                "kind": passage_kind,
                "tag": local_tag(element.tag),
                "xml_path": xml_path,
                "text": normalize_xml_text(element),
            })
            info["passage_count"] += 1
    info["status"] = "extracted"
    return info


def iter_input_files(input_dir):
    input_dir = Path(input_dir)
    if not input_dir.is_dir():
        raise FoundationError("input directory not found or not a directory: %s" % input_dir)
    for root, directories, filenames in os.walk(str(input_dir), followlinks=False):
        directories.sort()
        filenames.sort()
        for filename in filenames:
            path = Path(root) / filename
            if path.is_file():
                yield path


def update_after_inspection(context, output_dir, records, inspection_uncertainty):
    output_dir = Path(output_dir)
    work = context["work"]
    result_path = output_dir / "result.json"
    result = existing_result(output_dir)
    state = load_run_status(work)
    schema = context["schema"]
    sources = [concise_source(record) for record in records]
    prior_uncertainty = state.get("uncertainty", result.get("uncertainty", []))
    if not isinstance(prior_uncertainty, list):
        prior_uncertainty = [prior_uncertainty]
    uncertainty = append_unique(prior_uncertainty, inspection_uncertainty)

    combined = copy.deepcopy(result)
    if allows_key(schema, "case_id"):
        combined["case_id"] = context["case_id"]
    if allows_key(schema, "sources"):
        combined["sources"] = adapt_runtime_value(
            "sources", sources, key_schema(schema, "sources", schema), schema
        )
    if allows_key(schema, "uncertainty"):
        combined["uncertainty"] = adapt_runtime_value(
            "uncertainty", uncertainty, key_schema(schema, "uncertainty", schema), schema
        )
    dropped = []
    projected = project_value(combined, schema, schema, dropped=dropped)
    atomic_write_json(result_path, projected)
    errors = collect_validation_errors(projected, context)
    updates = {
        "case_id": context["case_id"],
        "status": state.get("status", "partial"),
        "result_status": projected.get("status"),
        "sources": sources,
        "uncertainty": uncertainty,
        "source_index": str(work / "source-index.json"),
        "tool_versions": str(work / "tool-versions.json"),
        "last_operation": {"name": "inspect", "at": utc_now()},
        "result_validation_errors": errors,
    }
    if dropped:
        updates["projected_out_keys"] = sorted(set(dropped))
    update_run_status(work, updates)
    return projected, errors


def command_inspect(args):
    # Initialize first so a valid early partial result survives later failures.
    context, _, _ = initialize_result(args.input, args.work, args.output)
    work = Path(args.work)
    versions = tool_versions()
    atomic_write_json(work / "tool-versions.json", versions)

    records = []
    extraction_uncertainty = []
    for path in iter_input_files(args.input):
        relative = path.relative_to(Path(args.input)).as_posix()
        source_id = source_id_for(relative)
        record = {
            "source_id": source_id,
            "path": relative,
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
            "type": file_type(path),
            "status": "indexed",
        }
        try:
            if record["type"] == "pdf":
                record.update(extract_pdf(path, work / "sources" / source_id, source_id))
                if record.get("encrypted"):
                    extraction_uncertainty.append(
                        "%s: encrypted PDF text was not extracted; no password was attempted." % relative
                    )
                elif record.get("status") in {"extraction_failed", "partial"}:
                    extraction_uncertainty.append(
                        "%s: PDF extraction issue: %s" %
                        (relative, record.get("extraction_error", "unknown error"))
                    )
            elif record["type"] == "xml":
                record.update(extract_xml(path, work / "sources" / source_id, source_id))
                if record.get("status") == "extraction_failed":
                    extraction_uncertainty.append(
                        "%s: XML extraction issue: %s" %
                        (relative, record.get("extraction_error", "unknown error"))
                    )
            # pptx/potx intentionally remain index-only for the deck script.
        except Exception as exc:
            record["status"] = "extraction_failed"
            record["extraction_error"] = "%s: %s" % (type(exc).__name__, exc)
            extraction_uncertainty.append("%s: extraction failed: %s: %s" %
                                          (relative, type(exc).__name__, exc))
        records.append(record)

    counts = {kind: sum(1 for record in records if record["type"] == kind)
              for kind in ("pdf", "xml", "pptx", "potx")}
    failures = sum(1 for record in records
                   if record.get("status") in {"extraction_failed", "partial", "encrypted_skipped"})
    index = {
        "case_id": context["case_id"],
        "input_root": str(Path(args.input)),
        "created_at": utc_now(),
        "file_count": len(records),
        "counts": counts,
        "attention_count": failures,
        "files": records,
    }
    atomic_write_json(work / "source-index.json", index)
    _, validation_errors = update_after_inspection(
        context, args.output, records, extraction_uncertainty
    )
    print("inspect complete: files=%d pdf=%d xml=%d pptx=%d potx=%d attention=%d" %
          (len(records), counts["pdf"], counts["xml"], counts["pptx"],
           counts["potx"], failures))
    print("index=%s result=%s" %
          (work / "source-index.json", Path(args.output) / "result.json"))
    if validation_errors:
        print("result remains partial; validate-result currently reports %d error(s)" %
              len(validation_errors))
    return 0


def command_init(args):
    _, result, errors = initialize_result(args.input, args.work, args.output)
    print("initialized result=%s case_id=%s fields=%d validation_errors=%d" %
          (Path(args.output) / "result.json", result.get("case_id", "<closed-contract>"),
           len(result), len(errors)))
    return 0


def command_finalize(args):
    work = Path(args.work)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    result_path = output_dir / "result.json"
    if not result_path.exists():
        initialize_result(args.input, args.work, args.output)
    context = prepare_case(args.input, args.work, snapshot=False)
    existing = existing_result(output_dir)
    state = load_run_status(work)
    payload_path = Path(args.payload)
    payload = read_json_object(payload_path, "finalize payload")
    payload_sha256 = sha256_file(payload_path)
    if "case_id" in payload and not same_json_value(payload["case_id"], context["case_id"]):
        message = ("payload case_id %r does not match case.json case_id %r" %
                   (payload["case_id"], context["case_id"]))
        update_run_status(work, {"status": "blocked", "errors": [message],
                                 "last_operation": {"name": "finalize", "at": utc_now()}})
        raise FoundationError(message)

    schema = context["schema"]
    combined = copy.deepcopy(existing)
    # Restore runtime information kept outside a closed result contract.
    runtime = runtime_seed(context, state, existing)
    for key, value in runtime.items():
        if key not in combined:
            combined[key] = value
    # Closed contracts still retain runtime information in run-status.json.
    for key in ("status", "sources", "uncertainty", "change_records"):
        if key not in combined and key in state and not allows_key(schema, key):
            combined[key] = copy.deepcopy(state[key])
    for key, value in payload.items():
        if key in combined and key in ADDITIVE_KEYS and isinstance(combined[key], list) and isinstance(value, list):
            combined[key] = append_unique(combined[key], value)
        elif key in combined and isinstance(combined[key], dict) and isinstance(value, dict):
            combined[key] = deep_merge(combined[key], value)
        else:
            combined[key] = copy.deepcopy(value)
    if allows_key(schema, "case_id"):
        combined["case_id"] = context["case_id"]

    dropped = []
    projected = project_value(combined, schema, schema, dropped=dropped)
    if not isinstance(projected, dict):
        raise FoundationError("projected final result is not an object")
    errors = collect_validation_errors(projected, context)
    errors.extend(validate_final_result(projected, context, output_dir, work))
    if errors:
        update_run_status(work, {
            "case_id": context["case_id"],
            "status": "blocked",
            "errors": errors,
            "result_validation_errors": errors,
            "last_operation": {
                "name": "finalize", "at": utc_now(),
                "payload": str(payload_path), "payload_sha256": payload_sha256,
                "result_written": False,
            },
        })
        raise FoundationError(_validation_message(errors))

    atomic_write_json(result_path, projected)
    source_state = combined.get("sources", state.get("sources", []))
    if "sources" not in payload and allows_key(schema, "sources") and state.get("sources"):
        # Keep the richer inspection records when the result only stores paths.
        source_state = state["sources"]
    canonical_status = payload.get(
        "status", state.get("status", combined.get("status", "partial"))
    )
    if "status" not in payload and canonical_status == "blocked":
        canonical_status = projected.get("status") or "partial"
    updates = {
        "case_id": context["case_id"],
        "status": canonical_status,
        "result_status": projected.get("status"),
        "sources": source_state,
        "uncertainty": combined.get("uncertainty", state.get("uncertainty", [])),
        "change_records": combined.get("change_records", state.get("change_records", [])),
        "errors": [],
        "result_validation_errors": [],
        "result_path": str(result_path),
        "last_operation": {
            "name": "finalize", "at": utc_now(),
            "payload": str(payload_path), "payload_sha256": payload_sha256,
            "result_written": True,
        },
    }
    if dropped:
        updates["projected_out_keys"] = sorted(set(dropped))
    else:
        updates["projected_out_keys"] = []
    update_run_status(work, updates)
    print("finalized result=%s case_id=%s fields=%d projected_out=%d" %
          (result_path, projected.get("case_id", "<closed-contract>"),
           len(projected), len(set(dropped))))
    return 0


def command_validate(args):
    context = prepare_case(args.input, args.work, snapshot=False)
    result_path = Path(args.output) / "result.json"
    result = read_json_object(result_path, "result.json")
    errors = collect_validation_errors(result, context)
    if getattr(args, "final", False):
        errors.extend(validate_final_result(result, context, args.output, args.work))
    if errors:
        print(_validation_message(errors), file=sys.stderr)
        return 1
    print("valid result=%s case_id=%s" %
          (result_path, result.get("case_id", "<closed-contract>")))
    return 0


def _atomic_copy_binary(source, destination):
    """Copy bytes atomically with a temporary file beside the destination."""
    source, destination = Path(source), Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        dir=str(destination.parent), prefix=".%s." % destination.name, suffix=".tmp"
    )
    committed = False
    try:
        with os.fdopen(fd, "wb") as out_handle, source.open("rb") as in_handle:
            while True:
                block = in_handle.read(1024 * 1024)
                if not block:
                    break
                out_handle.write(block)
            out_handle.flush()
            os.fsync(out_handle.fileno())
        os.replace(temporary, str(destination))
        committed = True
    finally:
        if not committed:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass


def command_stage_output(args):
    """Copy the current audited manifests into output and stage a closing payload.

    This removes deterministic copy/path bookkeeping from the closing path; it
    never supplies scientific content, uncertainty or change records, and it
    refuses a failed audit or any artifact whose hash differs from the audit.
    """
    work = Path(args.work).resolve()
    output_dir = Path(args.output).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    context = prepare_case(args.input, args.work, snapshot=False)
    case_id = context["case_id"]
    manifests = {
        "deck-export.json": work / "deck-export.json",
        "deck-audit.json": work / "deck-audit.json",
        "deck-package.json": work / "deck-package.json",
    }
    missing = [name for name, path in manifests.items() if not path.is_file()]
    if missing:
        raise FoundationError("stage-output requires current work manifests: %s" % ", ".join(missing))
    export = read_json_object(manifests["deck-export.json"], "deck export manifest")
    audit = read_json_object(manifests["deck-audit.json"], "deck audit")
    if audit.get("case_id") != case_id:
        raise FoundationError("deck audit case_id %r does not match case.json case_id %r" %
                              (audit.get("case_id"), case_id))
    if audit.get("status") not in ("partial", "complete") or audit.get("errors"):
        raise FoundationError("current deck audit is failed or contains errors; "
                              "run audit after the final export and fix all errors before staging output")
    existing = existing_result(output_dir)
    state = load_run_status(work)

    def output_artifact(field, default):
        raw = existing.get(field)
        if not isinstance(raw, str) or not raw.strip():
            raw = default
        candidate = Path(raw)
        resolved = (output_dir / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
        try:
            relative = resolved.relative_to(output_dir).as_posix()
        except ValueError:
            raise FoundationError("$%s resolves outside the output directory: %s" % (field, raw))
        if not resolved.is_file():
            raise FoundationError("$%s artifact is missing: %s" % (field, raw))
        return resolved, relative

    pptx, pptx_rel = output_artifact("presentation", "presentation.pptx")
    pdf, pdf_rel = output_artifact("pdf", "presentation.pdf")
    evidence_map, em_rel = output_artifact("evidence_map", "evidence-map.json")
    notes, notes_rel = output_artifact("speaker_notes", "speaker-notes.md")
    early = (audit.get("early_artifacts") or {}).get("files", {})
    render = audit.get("render") or {}
    expected = {
        "presentation": (pptx_rel, pptx, audit.get("pptx_sha256")),
        "pdf": (pdf_rel, pdf, (render.get("export_manifest") or {}).get("pdf_sha256")),
        "evidence_map": (em_rel, evidence_map, (early.get("evidence_map") or {}).get("sha256")),
        "speaker_notes": (notes_rel, notes, (early.get("speaker_notes") or {}).get("sha256")),
    }
    for label, (_, resolved, expected_hash) in expected.items():
        if not isinstance(expected_hash, str) or not expected_hash:
            raise FoundationError("deck audit has no current hash for %s; rerun audit" % label)
        if sha256_file(resolved) != expected_hash:
            raise FoundationError("%s hash differs from the current deck audit; rerun audit before staging" % label)
    pngs = render.get("pngs") or []
    if not pngs:
        raise FoundationError("deck audit has no rendered page PNG records; rerun audit")
    existing_previews = existing.get("png_previews")
    if isinstance(existing_previews, list) and existing_previews and isinstance(existing_previews[0], str):
        png_dir = (output_dir / existing_previews[0]).resolve().parent
    else:
        png_dir = output_dir / "presentation-png"
    preview_rels = []
    for record in pngs:
        name = record.get("file") if isinstance(record, dict) else None
        expected_hash = record.get("sha256") if isinstance(record, dict) else None
        if not isinstance(name, str) or not name or not isinstance(expected_hash, str) or not expected_hash:
            raise FoundationError("deck audit PNG record is incomplete")
        candidate = (png_dir / Path(name).name).resolve()
        try:
            relative = candidate.relative_to(output_dir).as_posix()
        except ValueError:
            raise FoundationError("audited PNG resolves outside the output directory: %s" % name)
        if not candidate.is_file():
            raise FoundationError("audited PNG is missing from output: %s" % relative)
        if sha256_file(candidate) != expected_hash:
            raise FoundationError("PNG hash differs from the current deck audit: %s" % relative)
        preview_rels.append(relative)
    page_count = render.get("page_count")
    if isinstance(page_count, int) and len(preview_rels) != page_count:
        raise FoundationError("audited PNG count %d differs from audited PDF page count %d" %
                              (len(preview_rels), page_count))
    audit_export = render.get("export_manifest") or {}
    if audit_export:
        same_pngs = [
            (item.get("file"), item.get("sha256")) for item in audit_export.get("pngs", [])
            if isinstance(item, dict)
        ] == [(item.get("file"), item.get("sha256")) for item in export.get("pngs", []) if isinstance(item, dict)]
        if (audit_export.get("pptx_sha256") != export.get("pptx_sha256") or
                audit_export.get("pdf_sha256") != export.get("pdf_sha256") or not same_pngs):
            raise FoundationError("work/deck-export.json changed after the current audit; rerun audit")
    copies = [
        (manifests["deck-export.json"], output_dir / "render-version-record.json"),
        (manifests["deck-export.json"], output_dir / "deck-export.json"),
        (manifests["deck-audit.json"], output_dir / "deck-audit.json"),
        (manifests["deck-package.json"], output_dir / "deck-package.json"),
    ]
    if (work / "visual-review.json").is_file():
        copies.append((work / "visual-review.json", output_dir / "visual-review.json"))
    for source, destination in copies:
        _atomic_copy_binary(source, destination)
    uncertainty = existing.get("uncertainty") or state.get("uncertainty") or []
    change_records = existing.get("change_records") or state.get("change_records") or []
    payload = {
        "case_id": case_id,
        "status": existing.get("status") or state.get("status") or "partial",
        "presentation": pptx_rel,
        "evidence_map": em_rel,
        "speaker_notes": notes_rel,
        "pdf": pdf_rel,
        "png_previews": preview_rels,
        "render_version_record": "render-version-record.json",
        "uncertainty": uncertainty,
        "change_records": change_records,
    }
    payload_path = work / "final-result-payload.staged.json"
    atomic_write_json(payload_path, payload)
    missing_fields = [name for name in ("uncertainty", "change_records") if not payload[name]]
    print("staged output artifacts: audit=%s package=%s export=%s render_version_record=%s" %
          (output_dir / "deck-audit.json", output_dir / "deck-package.json",
           output_dir / "deck-export.json", output_dir / "render-version-record.json"))
    print("payload=%s pages=%d missing_fields=%s" %
          (payload_path, len(preview_rels), ",".join(missing_fields) or "none"))
    if missing_fields:
        print("Add real %s to %s, then run finalize --payload %s and validate-result --final" %
              ("/".join(missing_fields), payload_path, payload_path), file=sys.stderr)
        return 2
    print("next: finalize --payload %s ; validate-result --final" % payload_path)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        description="Index research materials and maintain a contract-safe result.json."
    )
    parser.add_argument("--version", action="version", version=SCRIPT_VERSION)
    subparsers = parser.add_subparsers(dest="command", required=True)

    def common(subparser):
        subparser.add_argument("--input", default="/input", help="input directory (default: /input)")
        subparser.add_argument("--work", default="/app/work", help="work directory (default: /app/work)")
        subparser.add_argument("--output", default="/app/output", help="output directory (default: /app/output)")

    for name, handler, help_text in (
        ("inspect", command_inspect, "initialize early, index materials, and extract PDF/XML text"),
        ("init-result", command_init, "atomically create an early partial result from case.json"),
        ("finalize", command_finalize, "merge and project a flat Agent payload, then atomically update result"),
        ("validate-result", command_validate, "validate required keys, closed objects, types, and case_id"),
        ("stage-output", command_stage_output,
         "copy current audited manifests into output and stage the closing payload paths"),
    ):
        subparser = subparsers.add_parser(name, help=help_text)
        common(subparser)
        if name == "finalize":
            subparser.add_argument("--payload", required=True,
                                   help="flat JSON object containing Agent-provided contract fields")
        if name == "validate-result":
            subparser.add_argument("--final", action="store_true",
                                   help="also require real in-output artifacts, current audit hashes, page coverage and justified status")
        subparser.set_defaults(handler=handler)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except FoundationError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    except Exception as exc:
        # Keep the actual exception class/message visible and always fail nonzero.
        print("ERROR: unexpected %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
