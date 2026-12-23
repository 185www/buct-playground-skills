#!/usr/bin/env python3
"""Deterministic, resumable multistep scientific data analysis.

The Agent interprets the actual case and writes a plan; this program owns all
computed values, row lineage, figures, report numbers and result projection.
Only local files are used. No dataset-specific answers are embedded here.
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
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback
import uuid

import numpy as np
import pandas as pd

STAGES = ("import", "clean", "analyze", "visualize", "report")
SCHEMA_VERSION = "1.0.0"
MISSING_DEFAULT = ["", "NA", "N/A", "NaN", "nan", "null", "None"]
AUTO_PATHS = {
    "case_id": "case_id", "status": "status", "run_status": "status",
    "sources": "sources", "source": "sources", "source_status": "source_status",
    "source_states": "source_status", "uncertainty": "uncertainty",
    "uncertainties": "uncertainty", "change_records": "change_records",
    "changes": "change_records", "data_profile": "data_profile",
    "input_profile": "data_profile", "field_mapping": "field_mapping",
    "schema": "field_mapping", "cleaning": "cleaning",
    "cleaning_summary": "cleaning", "statistics": "analyses",
    "statistical_results": "analyses", "analysis_results": "analyses",
    "analyses": "analyses", "figures": "figures", "visualizations": "figures",
    "queries": "queries", "artifacts": "artifacts", "quality": "quality",
    "quality_checks": "quality", "errors": "errors", "report": "artifacts.report",
    "report_path": "artifacts.report", "task_responses": "task_responses",
    "run": "run", "provenance": "run",
}


class StageError(Exception):
    def __init__(self, category, message, details=None, retryable=False):
        super().__init__(message)
        self.category = category
        self.message = message
        self.details = details or {}
        self.retryable = retryable

    def as_dict(self, stage=None):
        value = {"category": self.category, "message": self.message,
                 "retryable": self.retryable}
        if stage:
            value["stage"] = stage
        if self.details:
            value["details"] = self.details
        return value


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def dump_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(clean_json(value), ensure_ascii=False, indent=2,
                      sort_keys=True, allow_nan=False) + "\n"
    atomic_write(path, text)


def atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=path.name + ".", delete=False) as handle:
            temp = Path(handle.name)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except PermissionError as exc:
        raise StageError("permission_failure", f"Cannot write {path}: {exc}") from exc
    except OSError as exc:
        raise StageError("tool_failure", f"Atomic write failed for {path}: {exc}") from exc
    finally:
        if "temp" in locals() and temp.exists():
            try:
                temp.unlink()
            except OSError:
                pass


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical_hash(value):
    return sha256_bytes(json.dumps(clean_json(value), sort_keys=True,
                                   ensure_ascii=False, separators=(",", ":"),
                                   allow_nan=False).encode("utf-8"))


def clean_json(value):
    if isinstance(value, dict):
        return {str(k): clean_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean_json(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return float(value) if math.isfinite(float(value)) else None
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if value is pd.NA:
        return None
    return value


def read_json(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise StageError("input_unreadable", f"Required file not found: {path}") from exc
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise StageError("input_unreadable", f"Invalid UTF-8 JSON: {path}: {exc}") from exc


def relative_safe(root, relative):
    if not relative or Path(relative).is_absolute():
        raise StageError("task_contract_failure", f"Source path must be relative: {relative}")
    root = Path(root).resolve()
    target = (root / relative).resolve()
    if target != root and root not in target.parents:
        raise StageError("task_contract_failure", f"Source escapes input root: {relative}")
    return target


def is_ignored_input(path):
    parts = {p.lower() for p in path.parts}
    return (bool(parts & {"output", "work", "__pycache__"}) or
            path.name in {"result.json", "run-manifest.json", "audit.json"} or
            path.name.endswith((".png", ".pdf", ".docx", ".pptx")) and "output" in parts)


def list_inputs(input_root):
    root = Path(input_root).resolve()
    if not root.is_dir():
        raise StageError("input_unreadable", f"Input directory does not exist: {root}")
    files, ignored = {}, []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise StageError("input_unreadable", f"Symlink input is not accepted: {path}")
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if is_ignored_input(rel):
            ignored.append(str(rel))
            continue
        try:
            files[str(rel)] = {"sha256": sha256_file(path), "bytes": path.stat().st_size}
        except PermissionError as exc:
            raise StageError("permission_failure", f"Cannot read input: {path}") from exc
    for required in ("case.json", "task.md"):
        if required not in files:
            raise StageError("task_contract_failure", f"Missing /input/{required}")
    return files, ignored


def skill_code_hash():
    root = Path(__file__).resolve().parent.parent
    digest = hashlib.sha256()
    for pattern in ("scripts/*.py", "schemas/*.json", "assets/*"):
        for path in sorted(root.glob(pattern)):
            if path.is_file():
                digest.update(str(path.relative_to(root)).encode())
                digest.update(path.read_bytes())
    return digest.hexdigest()


def contract_spec(case):
    contract = case.get("output_contract")
    if contract is None:
        raise StageError("task_contract_failure", "case.json has no output_contract")
    if isinstance(contract, dict) and "properties" in contract:
        properties = contract["properties"]
        required = set(contract.get("required", properties.keys()))
        answer = {}
        for k, v in properties.items():
            child = dict(v) if isinstance(v, dict) else {}
            # Keep any JSON-Schema object-level `required` list intact; the top-level
            # requirement flag lives under its own key so recursion is not clobbered.
            child["field_required"] = k in required
            answer[k] = child
        # A required key with no declared subschema must still be projected/validated;
        # dropping it silently would let a closed result omit a required contract field.
        for key in sorted(required - set(properties)):
            answer[str(key)] = {"field_required": True, "undeclared_required": True}
        return answer
    if isinstance(contract, dict) and "fields" in contract:
        return contract_spec({"output_contract": contract["fields"]})
    if isinstance(contract, dict):
        return {str(k): v if isinstance(v, dict) else {"description": str(v), "required": True}
                for k, v in contract.items()}
    if isinstance(contract, list):
        answer = {}
        for item in contract:
            if isinstance(item, str):
                answer[item] = {"required": True}
            elif isinstance(item, dict):
                key = item.get("name", item.get("key", item.get("field", item.get("id"))))
                if not key:
                    raise StageError("task_contract_failure", "Contract list item has no name/key/field/id")
                answer[str(key)] = dict(item, required=item.get("required", True))
            else:
                raise StageError("task_contract_failure", "Unsupported output_contract list item")
        return answer
    if isinstance(contract, str):
        return {contract: {"required": True}}
    raise StageError("task_contract_failure", "Unsupported output_contract type")


def get_path(value, path):
    if path in ("", "."):
        return value
    current = value
    for match in re.finditer(r"([^.\[\]]+)|\[(\d+)\]", path):
        key, index = match.groups()
        try:
            if index is not None:
                current = current[int(index)]
            elif isinstance(current, dict):
                current = current[key]
            else:
                raise KeyError(key)
        except (KeyError, IndexError, TypeError) as exc:
            raise StageError("task_contract_failure", f"Cannot resolve projection path: {path}") from exc
    return current


def allows_null(spec):
    kind = spec.get("type")
    kinds = kind if isinstance(kind, list) else [kind] if kind else []
    return "null" in kinds or spec.get("nullable") is True


def field_required(spec):
    """Top-level contract requirement, separate from a JSON-Schema `required` list."""
    if "field_required" in spec:
        return bool(spec["field_required"])
    value = spec.get("required", True)
    return True if isinstance(value, list) else bool(value)


def adapt_type(value, spec):
    kind = spec.get("type")
    kinds = kind if isinstance(kind, list) else [kind] if kind else []
    if isinstance(value, dict) and "array" in kinds:
        return list(value.values())
    return value


def project_value(value, spec, path):
    """Recursively shape canonical data without opening a closed subschema."""
    value = adapt_type(value, spec)
    if value is None:
        return None
    properties = spec.get("properties")
    if isinstance(value, dict) and isinstance(properties, dict):
        projected = {}
        for key, child_spec in properties.items():
            child = value.get(key)
            projected[key] = project_value(child, child_spec, f"{path}.{key}") if isinstance(child_spec, dict) else child
        additional = spec.get("additionalProperties", True)
        if additional is not False:
            for key, child in value.items():
                if key not in properties:
                    projected[key] = project_value(child, additional, f"{path}.{key}") if isinstance(additional, dict) else child
        return projected
    if isinstance(value, dict) and spec.get("additionalProperties") is False:
        return {}
    items = spec.get("items")
    if isinstance(value, list) and isinstance(items, dict):
        return [project_value(item, items, f"{path}[{index}]") for index, item in enumerate(value)]
    return value


def project_result(canonical, spec, mapping):
    mapping = mapping or {}
    unknown = set(mapping) - set(spec)
    if unknown:
        raise StageError("task_contract_failure", f"Projection adds closed-contract keys: {sorted(unknown)}")
    result, unresolved = {}, []
    for key, field_spec in spec.items():
        rule = mapping.get(key)
        if rule is None:
            path = AUTO_PATHS.get(key.lower())
            rule = {"path": path} if path else None
        if isinstance(rule, str):
            rule = {"path": rule}
        if rule is None:
            result[key] = None
            if field_required(field_spec):
                unresolved.append(key)
            continue
        try:
            if "literal" in rule:
                raise StageError("task_contract_failure", "Literal projection is disabled; computed outputs must resolve a canonical path")
            value = get_path(canonical, rule["path"])
            if rule.get("shape") == "list" and isinstance(value, dict):
                value = list(value.values())
            result[key] = project_value(value, field_spec, key)
            # A resolved JSON null is valid when the actual schema permits null.
            if value is None and field_required(field_spec) and not allows_null(field_spec):
                unresolved.append(key)
        except StageError:
            result[key] = None
            if field_required(field_spec):
                unresolved.append(key)
    if "case_id" not in result:
        result["case_id"] = canonical["case_id"]
    return result, unresolved


def validate_result_types(result, spec, final=False):
    problems = []
    type_map = {"object": dict, "array": list, "string": str, "number": (int, float),
                "integer": int, "boolean": bool}

    def matches_type(value, kind):
        if kind not in type_map:
            return True
        if kind in {"number", "integer"} and isinstance(value, bool):
            return False
        return isinstance(value, type_map[kind])

    def validate(value, field_spec, path, required, parent_has_key=True):
        if final and required and (not parent_has_key or value is None and not allows_null(field_spec) or value == ""):
            problems.append(f"required field is empty: {path}")
            return
        if value is None:
            return
        kind = field_spec.get("type")
        kinds = kind if isinstance(kind, list) else [kind] if kind else []
        if kinds and not any(matches_type(value, k) for k in kinds):
            problems.append(f"type mismatch: {path}; expected {kind}")
            return
        if isinstance(value, float) and not math.isfinite(value):
            problems.append(f"non-finite number: {path}")
        if isinstance(value, dict):
            properties = field_spec.get("properties", {})
            if isinstance(properties, dict):
                raw_required = field_spec.get("required", [])
                required_names = set(raw_required) if isinstance(raw_required, (list, tuple)) else set()
                for key, child_spec in properties.items():
                    if isinstance(child_spec, dict):
                        validate(value.get(key), child_spec, f"{path}.{key}", key in required_names, key in value)
                # JSON Schema may require a key that the subschema never declares; it
                # cannot be satisfied silently by omission from a closed projection.
                for key in sorted(required_names - set(properties)):
                    child = value.get(key)
                    if key not in value or child is None or child == "":
                        problems.append(f"required field is empty: {path}.{key}")
                if field_spec.get("additionalProperties") is False:
                    for key in sorted(set(value) - set(properties)):
                        problems.append(f"additional property is closed: {path}.{key}")
        if isinstance(value, list) and isinstance(field_spec.get("items"), dict):
            for index, item in enumerate(value):
                validate(item, field_spec["items"], f"{path}[{index}]", True)

    for key, field_spec in spec.items():
        validate(result.get(key), field_spec, key, field_required(field_spec), key in result)
    return problems


def load_task(input_root):
    try:
        return (Path(input_root) / "task.md").read_text(encoding="utf-8")
    except (UnicodeError, PermissionError, OSError) as exc:
        raise StageError("input_unreadable", f"Cannot read task.md: {exc}") from exc


def quick_profile(path, relative, max_rows=8):
    suffix = path.suffix.lower()
    try:
        if suffix in {".csv", ".tsv", ".txt"}:
            sep = "\t" if suffix == ".tsv" else ","
            frame = pd.read_csv(path, sep=sep, nrows=max_rows, encoding="utf-8-sig")
            return {"kind": "table", "columns": list(frame.columns),
                    "inferred_types": {c: str(t) for c, t in frame.dtypes.items()},
                    "sample": frame.to_dict(orient="records")}
        if suffix in {".xlsx", ".xls"}:
            frame = pd.read_excel(path, nrows=max_rows)
            return {"kind": "table", "columns": list(frame.columns),
                    "inferred_types": {c: str(t) for c, t in frame.dtypes.items()},
                    "sample": frame.to_dict(orient="records")}
        if suffix == ".json":
            value = read_json(path)
            rows = value if isinstance(value, list) else value.get("records", []) if isinstance(value, dict) else []
            return {"kind": "json_records", "columns": sorted({k for r in rows[:max_rows] if isinstance(r, dict) for k in r}),
                    "sample": rows[:max_rows]}
        if suffix in {".sqlite", ".sqlite3", ".db"}:
            uri = f"file:{path.as_posix()}?mode=ro"
            with sqlite3.connect(uri, uri=True, timeout=5) as db:
                db.execute("PRAGMA query_only=ON")
                tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
                schemas = {t: [dict(zip(("cid", "name", "type", "notnull", "default", "pk"), row))
                               for row in db.execute(f'PRAGMA table_info("{t.replace(chr(34), chr(34)*2)}")')] for t in tables}
            return {"kind": "sqlite", "tables": tables, "schemas": schemas}
    except StageError:
        raise
    except Exception as exc:
        raise StageError("input_unreadable", f"Cannot profile {relative}: {exc}") from exc
    return {"kind": "unprofiled", "suffix": suffix}


def initial_canonical(case_id, code_hash, run_id, revision):
    return {
        "case_id": case_id, "status": "in_progress", "sources": {},
        "source_status": {}, "uncertainty": [], "change_records": [], "data_profile": {},
        "field_mapping": {}, "cleaning": {}, "analyses": {}, "figures": {},
        "queries": {}, "artifacts": {"report": "report.md"}, "quality": {},
        "errors": [], "task_responses": {}, "run": {
            "schema_version": SCHEMA_VERSION, "run_id": run_id,
            "revision": revision, "code_sha256": code_hash,
            "manifest": "run-manifest.json"},
    }


def make_plan_draft(case_id, profiles):
    """Create an early source-bound skeleton, never an executable scientific plan."""
    sources = []
    used_ids = set()
    for rel, profile in profiles.items():
        if profile.get("status") != "available":
            continue
        stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(rel).stem).strip("_") or "source"
        if not stem[0].isalpha():
            stem = "source_" + stem
        source_id, suffix = stem, 2
        while source_id in used_ids:
            source_id = f"{stem}_{suffix}"
            suffix += 1
        used_ids.add(source_id)
        source = {"source_id": source_id, "path": rel,
                  "format": Path(rel).suffix.lower().lstrip("."), "max_rows": 100000,
                  "columns": {}}
        if source["format"] in {"sqlite", "sqlite3", "db"}:
            source["query"] = ""
        sources.append(source)
    return {"plan_version": "1.0", "case_id": case_id, "draft": True,
            "scientific_design": {"status": "needs_confirmation",
                                  "required_before_run": "Confirm task questions, source roles, joins, cleaning rules, estimands, independent sampling units, analyses, figures and contract mappings against task.md and the data dictionary."},
            "sources": sources, "joins": [], "cleaning": {}, "analyses": [], "figures": [],
            "task_responses": [], "output_mapping": {}, "report": {"formats": ["html"]}}


def discover(args, preserve_manifest=True):
    input_root, work, output = Path(args.input).resolve(), Path(args.work).resolve(), Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    hashes, ignored = list_inputs(input_root)
    case = read_json(input_root / "case.json")
    case_id = case.get("case_id", case.get("id"))
    if not isinstance(case_id, str) or not case_id:
        raise StageError("task_contract_failure", "case.json needs a non-empty case_id")
    task_text = load_task(input_root)
    spec = contract_spec(case)
    code_hash = skill_code_hash()
    manifest_path = work / "run-manifest.json"
    manifest = read_json(manifest_path) if preserve_manifest and manifest_path.exists() else None
    if manifest:
        if Path(manifest["input_root"]).resolve() != input_root:
            raise StageError("run_conflict", "Work directory belongs to a different input root")
        run_id, revision = manifest["run_id"], int(manifest.get("revision", 0))
    else:
        run_id, revision = str(uuid.uuid4()), 0
        manifest = {"schema_version": SCHEMA_VERSION, "run_id": run_id, "revision": 0,
                    "created_at": now(), "input_root": str(input_root),
                    "work_root": str(work), "output_root": str(output),
                    "code_sha256": code_hash, "stages": {}, "history": []}
    profiles, source_status, discovery_errors = {}, {}, []
    recognized = {".csv", ".tsv", ".txt", ".json", ".xlsx", ".xls", ".sqlite", ".sqlite3", ".db"}
    for rel, meta in hashes.items():
        if rel in {"case.json", "task.md"} or Path(rel).suffix.lower() not in recognized:
            continue
        try:
            profile = quick_profile(input_root / rel, rel)
            profile = {"path": rel, "status": "available", **profile}
            source_status[rel] = {"path": rel, "status": "available", "sha256": meta["sha256"]}
        except StageError as exc:
            # A broken profile is a source failure, not an empty table and not a reason
            # to discard other independently readable sources.
            error = exc.as_dict("discover")
            error["details"] = dict(error.get("details", {}), source_path=rel)
            profile = {"path": rel, "status": "failed", "kind": "unavailable", "error": error}
            source_status[rel] = {"path": rel, "status": "failed", "sha256": meta["sha256"], "error": error}
            discovery_errors.append(error)
        profiles[rel] = profile
    manifest.update({"input_hashes": hashes, "ignored_inputs": ignored,
                     "case_id": case_id, "task_sha256": hashes["task.md"]["sha256"],
                     "case_sha256": hashes["case.json"]["sha256"],
                     "code_sha256": code_hash, "last_discover_at": now()})
    dump_json(manifest_path, manifest)
    discovery = {"case_id": case_id, "contract_fields": spec, "input_hashes": hashes,
                 "ignored_inputs": ignored, "profiles": profiles, "source_status": source_status,
                 "available_sources": [rel for rel, state in source_status.items() if state["status"] == "available"],
                 "failed_sources": [rel for rel, state in source_status.items() if state["status"] == "failed"],
                 "errors": discovery_errors, "task_excerpt": task_text[:12000],
                 "code_sha256": code_hash, "run_id": run_id, "revision": revision}
    dump_json(work / "discovery.json", discovery)
    draft_path = work / "plan.draft.json"
    stale_draft = False
    if draft_path.exists():
        try:
            existing_draft = read_json(draft_path)
        except StageError:
            existing_draft = None
        # Refresh only files that still declare themselves an unconfirmed skeleton, so a
        # recovered/failed source is reflected without touching a reviewed formal plan.
        stale_draft = (isinstance(existing_draft, dict) and existing_draft.get("draft") is True
                       and isinstance(existing_draft.get("scientific_design"), dict)
                       and existing_draft["scientific_design"].get("status") == "needs_confirmation")
    if not draft_path.exists() or stale_draft:
        dump_json(draft_path, make_plan_draft(case_id, profiles))
    canonical = initial_canonical(case_id, code_hash, run_id, revision)
    canonical["data_profile"] = profiles
    canonical["source_status"] = source_status
    canonical["sources"] = {Path(rel).stem: {"path": rel, **meta,
                                             "discovery_status": source_status.get(rel, {}).get("status", "not_tabular")}
                            for rel, meta in hashes.items() if rel not in {"case.json", "task.md"}}
    canonical["errors"] = discovery_errors.copy()
    canonical["uncertainty"] = [{"stage": "discover", "message": "Analysis plan and stages are not yet complete."}]
    canonical["uncertainty"].extend({"stage": "discover", "source_path": rel,
                                     "message": state["error"]["message"]}
                                    for rel, state in source_status.items() if state["status"] == "failed")
    if profiles and not discovery["available_sources"]:
        canonical["status"] = "failed"
    result, unresolved = project_result(canonical, spec, {})
    canonical["quality"] = {"contract_valid": not unresolved, "unresolved_contract_fields": unresolved,
                            "final_semantic_audit": "not_run"}
    result, _ = project_result(canonical, spec, {})
    dump_json(output / "result.json", result)
    atomic_write(output / "report.md", render_report(canonical, read_json(input_root / "case.json"), task_text))
    if (output / "report.html").is_file():
        atomic_write(output / "report.html", render_html((output / "report.md").read_text(encoding="utf-8")))
    dump_json(work / "canonical-result.json", canonical)
    return discovery


def single_statement_sql(query):
    """Allow quoted/commented semicolons but reject unquoted extra statements."""
    text = query.strip()
    semicolons, state, i = [], None, 0
    while i < len(text):
        ch, nxt = text[i], text[i + 1] if i + 1 < len(text) else ""
        if state == "line_comment":
            if ch == "\n":
                state = None
        elif state == "block_comment":
            if ch == "*" and nxt == "/":
                state = None
                i += 1
        elif state in {"single", "double", "backtick"}:
            quote = {"single": "'", "double": '"', "backtick": "`"}[state]
            if ch == quote:
                if nxt == quote:
                    i += 1
                else:
                    state = None
        elif state == "bracket":
            if ch == "]":
                state = None
        else:
            if ch == "-" and nxt == "-":
                state = "line_comment"
                i += 1
            elif ch == "/" and nxt == "*":
                state = "block_comment"
                i += 1
            elif ch == "'":
                state = "single"
            elif ch == '"':
                state = "double"
            elif ch == "`":
                state = "backtick"
            elif ch == "[":
                state = "bracket"
            elif ch == ";":
                semicolons.append(i)
        i += 1
    if semicolons:
        if semicolons != [len(text) - 1]:
            raise StageError("task_contract_failure", "Multiple SQL statements are forbidden")
        text = text[:semicolons[0]].rstrip()
    return text


def validate_plan(plan, case, input_hashes):
    if plan.get("draft") is True:
        raise StageError("task_contract_failure", "plan.draft.json is not executable; confirm the scientific design and save a formal plan.json")
    design = plan.get("scientific_design")
    if isinstance(design, dict) and design.get("status") != "confirmed":
        raise StageError("task_contract_failure", "Scientific design remains unconfirmed; the draft cannot bypass task/design review")
    required = ["plan_version", "case_id", "sources", "analyses", "figures"]
    for key in required:
        if key not in plan:
            raise StageError("task_contract_failure", f"Plan missing {key}")
    case_id = case.get("case_id", case.get("id"))
    if plan["case_id"] != case_id:
        raise StageError("task_contract_failure", "Plan case_id does not match actual case.json")
    if not isinstance(plan["sources"], list) or not plan["sources"]:
        raise StageError("task_contract_failure", "Plan needs at least one source")
    source_ids = set()
    for source in plan["sources"]:
        sid = source.get("source_id")
        if not sid or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", sid):
            raise StageError("task_contract_failure", f"Invalid source_id: {sid}")
        if sid in source_ids:
            raise StageError("task_contract_failure", f"Duplicate source_id: {sid}")
        source_ids.add(sid)
        if source.get("path") not in input_hashes:
            raise StageError("task_contract_failure", f"Source is not an actual discovered input: {source.get('path')}")
        max_rows = int(source.get("max_rows", 100000))
        if max_rows < 1 or max_rows > 100000:
            raise StageError("task_contract_failure", f"Source {sid} max_rows must be within 1..100000")
        if source.get("format", Path(source["path"]).suffix.lstrip(".")).lower() in {"sqlite", "sqlite3", "db"}:
            query = source.get("query", "").strip()
            if not re.match(r"^(SELECT|WITH)\b", query, re.I | re.S):
                raise StageError("task_contract_failure", f"SQLite source {sid} requires a SELECT/WITH query")
            try:
                single_statement_sql(query)
            except StageError as exc:
                raise StageError("task_contract_failure", f"Multiple SQL statements are forbidden: {sid}") from exc
    ids = set()
    for analysis in plan["analyses"]:
        aid = analysis.get("analysis_id")
        if not aid or aid in ids:
            raise StageError("task_contract_failure", f"Missing/duplicate analysis_id: {aid}")
        ids.add(aid)
    figure_ids = set()
    for figure in plan["figures"]:
        fid = figure.get("figure_id")
        if not fid or fid in figure_ids:
            raise StageError("task_contract_failure", f"Missing/duplicate figure_id: {fid}")
        figure_ids.add(fid)
    response_ids = set()
    for response in plan.get("task_responses", []):
        rid = response.get("response_id")
        if not rid or rid in response_ids:
            raise StageError("task_contract_failure", f"Missing/duplicate response_id: {rid}")
        response_ids.add(rid)
        if isinstance(response.get("value"), (int, float)) and "value_path" not in response:
            raise StageError("task_contract_failure", f"Numeric task response must use value_path: {rid}")
        if "value_path" not in response and not (response.get("analysis_ids") or response.get("source_refs")):
            raise StageError("task_contract_failure", f"Literal narrative response needs evidence references: {rid}")
        for aid in response.get("analysis_ids", []):
            if aid not in ids:
                raise StageError("task_contract_failure", f"Task response cites unknown analysis: {aid}")
    spec = contract_spec(case)
    mapping = plan.get("output_mapping", {})
    if any(isinstance(rule, dict) and "literal" in rule for rule in mapping.values()):
        raise StageError("task_contract_failure", "Literal output_mapping values are disabled; use canonical paths")
    unknown = set(mapping) - set(spec)
    if unknown:
        raise StageError("task_contract_failure", f"Closed output_contract rejects mapping keys: {sorted(unknown)}")


def source_format(source):
    return source.get("format", Path(source["path"]).suffix.lstrip(".")).lower()


def read_source(source, input_root, deadline):
    path = relative_safe(input_root, source["path"])
    fmt = source_format(source)
    encoding = source.get("encoding", "utf-8-sig")
    max_rows = int(source.get("max_rows", 100000))
    try:
        if fmt in {"csv", "tsv", "txt"}:
            sep = source.get("delimiter", "\t" if fmt == "tsv" else ",")
            frame = pd.read_csv(path, sep=sep, encoding=encoding, dtype=str,
                                keep_default_na=False, nrows=max_rows,
                                header=source.get("header", 0), names=source.get("column_names"))
        elif fmt in {"xlsx", "xls"}:
            frame = pd.read_excel(path, sheet_name=source.get("sheet", 0), dtype=str,
                                  keep_default_na=False, nrows=max_rows)
        elif fmt == "json":
            value = read_json(path)
            rows = value if isinstance(value, list) else value.get("records") if isinstance(value, dict) else None
            if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
                raise StageError("input_unreadable", f"JSON source {source['source_id']} is not a record list")
            frame = pd.DataFrame(rows[:max_rows])
        elif fmt in {"sqlite", "sqlite3", "db"}:
            original = single_statement_sql(source["query"])
            executed = f"SELECT * FROM ({original}) AS _bounded_query LIMIT {max_rows}"
            uri = f"file:{path.as_posix()}?mode=ro"
            with sqlite3.connect(uri, uri=True, timeout=5) as db:
                db.execute("PRAGMA query_only=ON")
                if deadline:
                    db.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 1000)
                frame = pd.read_sql_query(executed, db, dtype=str)
            source["_executed_query"] = executed
        else:
            raise StageError("task_unsupported", f"Unsupported source format: {fmt}")
    except StageError:
        raise
    except PermissionError as exc:
        raise StageError("permission_failure", f"Permission denied reading {path}") from exc
    except sqlite3.OperationalError as exc:
        category = "time_budget_exhausted" if "interrupted" in str(exc).lower() else "query_failure"
        raise StageError(category, f"SQLite query failed for {source['source_id']}: {exc}") from exc
    except Exception as exc:
        raise StageError("input_unreadable", f"Cannot import {source['source_id']}: {exc}") from exc
    if frame.columns.has_duplicates:
        raise StageError("input_unreadable", f"Duplicate column labels in {source['source_id']}")
    return frame


def normalize_columns(source, frame):
    mapping = source.get("columns", {})
    if not mapping:
        mapping = {c: {"source_name": c} for c in frame.columns}
    rename, used, normalized_mapping = {}, set(), {}
    for canonical, spec in mapping.items():
        spec = {"source_name": spec} if isinstance(spec, str) else spec
        normalized_mapping[canonical] = spec
        original = spec.get("source_name", canonical)
        if original not in frame.columns:
            raise StageError("required_field_missing", f"{source['source_id']} missing column {original}")
        if original in used:
            raise StageError("task_contract_failure", f"Source column mapped more than once: {original}")
        used.add(original)
        rename[original] = canonical
    frame = frame.rename(columns=rename)
    canonical_columns = [c for c in frame.columns if c in mapping]
    if not canonical_columns:
        raise StageError("required_field_missing", f"No mapped columns retained for {source['source_id']}")
    return frame[canonical_columns], normalized_mapping


def run_import(ctx):
    plan, input_root = ctx["plan"], Path(ctx["manifest"]["input_root"])
    rows, sources, queries, field_mapping = [], {}, {}, {}
    source_tables = {}
    for source in plan["sources"]:
        source = dict(source)
        sid = source["source_id"]
        frame = read_source(source, input_root, ctx.get("deadline"))
        frame, mapping = normalize_columns(source, frame)
        if len(frame) == 0 and not source.get("allow_empty", False):
            raise StageError("data_issue", f"Source/query returned zero rows: {sid}")
        if len(frame) > int(source.get("max_rows", 100000)):
            raise StageError("data_issue", f"Source exceeded row bound: {sid}")
        key = source.get("primary_key", [])
        key = [key] if isinstance(key, str) else key
        for column in key:
            if column not in frame.columns:
                raise StageError("required_field_missing", f"Primary key not mapped in {sid}: {column}")
        null_keys = int(frame[key].isna().sum().sum()) if key else 0
        duplicate_keys = int(frame.duplicated(key, keep=False).sum()) if key else 0
        if key and source.get("primary_key_strict", False) and (null_keys or duplicate_keys):
            raise StageError("data_issue", f"Primary key violations in {sid}", {"null_keys": null_keys, "duplicate_rows": duplicate_keys})
        unit_by_column = {c: (s.get("unit") if isinstance(s, dict) else None) for c, s in mapping.items()}
        source_tables[sid] = (frame, mapping)
        sources[sid] = {"source_id": sid, "path": source["path"], "format": source_format(source),
                        "sha256": ctx["manifest"]["input_hashes"][source["path"]]["sha256"],
                        "rows": len(frame), "columns": list(frame.columns), "primary_key": key,
                        "primary_key_null_rows": null_keys, "primary_key_duplicate_rows": duplicate_keys,
                        "units": unit_by_column, "data_dictionary": mapping}
        field_mapping[sid] = mapping
        if source.get("query"):
            queries[sid] = {"original_sql": source["query"], "executed_sql": source["_executed_query"],
                            "read_only": True, "row_limit": int(source.get("max_rows", 100000)),
                            "rows": len(frame), "database_sha256": sources[sid]["sha256"]}
        for index, record in frame.iterrows():
            values = {c: none_if_missing(v, plan.get("missing_tokens", MISSING_DEFAULT)) for c, v in record.items()}
            rows.append({"temporary_id": f"{sid}:{index + 2}", "source_refs": [{"source_id": sid, "row_number": int(index) + 2}],
                         "values": values, "raw_values": values.copy(), "_source": sid})
    if not source_tables:
        raise StageError("data_issue", "No source tables imported")
    join_report = []
    joins = plan.get("joins", [])
    if joins:
        left_id = joins[0].get("left")
        if left_id not in source_tables:
            raise StageError("task_contract_failure", "First join left source is unknown")
        left_frame, _ = source_tables[left_id]
        joined = left_frame.copy()
        joined["_refs"] = [[{"source_id": left_id, "row_number": int(i) + 2}] for i in left_frame.index]
        joined["_raw"] = [{c: none_if_missing(v, plan.get("missing_tokens", MISSING_DEFAULT)) for c, v in r.items()}
                          for _, r in left_frame.iterrows()]
        for join in joins:
            if join["left"] != left_id:
                raise StageError("task_contract_failure", "This bounded chain requires every join.left to equal the first left source")
            right_id = join["right"]
            if right_id not in source_tables:
                raise StageError("task_contract_failure", f"Unknown join right source: {right_id}")
            right, _ = source_tables[right_id]
            lk, rk = join.get("left_keys", []), join.get("right_keys", [])
            if not lk or len(lk) != len(rk) or any(k not in joined for k in lk) or any(k not in right for k in rk):
                raise StageError("required_field_missing", f"Invalid join keys for {left_id}/{right_id}")
            left_counts = joined.groupby(lk, dropna=False).size()
            right_counts = right.groupby(rk, dropna=False).size()
            right_fanout = int(right_counts.max()) if len(right_counts) else 0
            left_fanout = int(left_counts.max()) if len(left_counts) else 0
            validate = join.get("validate", "many_to_one")
            if validate in {"one_to_one", "one_to_many"} and left_fanout > 1:
                raise StageError("data_issue", f"Join left cardinality violates {validate}", {"max_left_matches": left_fanout})
            if validate in {"one_to_one", "many_to_one"} and right_fanout > 1:
                raise StageError("data_issue", f"Join fan-out violates {validate}", {"max_right_matches": right_fanout})
            if right_fanout > 1 and not join.get("allow_row_expansion", False):
                raise StageError("data_issue", "Join would fan out; set explicit validation and allow_row_expansion only if intended")
            how = join.get("how", "left")
            if how not in {"left", "inner"}:
                raise StageError("task_unsupported", "Only left/inner joins are supported")
            right_key_lookup = {}
            for idx, rec in right.iterrows():
                key_tuple = tuple(rec[k] for k in rk)
                right_key_lookup.setdefault(key_tuple, []).append(idx)
            new_rows, unmatched = [], 0
            collision_columns = set(joined.columns) & set(right.columns) - set(lk) - set(rk) - {"_refs", "_raw"}
            if collision_columns:
                raise StageError("task_contract_failure", f"Join column collisions require distinct canonical names: {sorted(collision_columns)}")
            for _, rec in joined.iterrows():
                key_tuple = tuple(rec[k] for k in lk)
                matches = right_key_lookup.get(key_tuple, [])
                if not matches:
                    unmatched += 1
                    if how == "inner":
                        continue
                    base = rec.to_dict()
                    base.update({c: None for c in right.columns if c not in base})
                    new_rows.append(base)
                for idx in matches:
                    rr = right.loc[idx]
                    base = rec.to_dict()
                    for c in right.columns:
                        if c not in rk or c not in lk:
                            base[c] = rr[c]
                    base["_refs"] = rec["_refs"] + [{"source_id": right_id, "row_number": int(idx) + 2}]
                    base["_raw"] = dict(rec["_raw"], **{c: none_if_missing(rr[c], plan.get("missing_tokens", MISSING_DEFAULT)) for c in right.columns})
                    new_rows.append(base)
            joined = pd.DataFrame(new_rows)
            join_report.append({"left": left_id, "right": right_id, "left_keys": lk, "right_keys": rk,
                                "how": how, "validate": validate, "max_left_key_count": left_fanout,
                                "max_right_key_count": right_fanout, "unmatched_left_rows": unmatched,
                                "rows_after": len(joined), "row_expansion_allowed": join.get("allow_row_expansion", False)})
        rows = []
        for idx, rec in joined.iterrows():
            values = {c: none_if_missing(v, plan.get("missing_tokens", MISSING_DEFAULT)) for c, v in rec.items() if not c.startswith("_")}
            rows.append({"temporary_id": f"joined:{idx + 1}", "source_refs": rec["_refs"],
                         "values": values, "raw_values": rec["_raw"], "_source": left_id})
    for index, row in enumerate(rows, 1):
        row["record_id"] = f"R{index:08d}"
        row.pop("temporary_id", None)
        row.pop("_source", None)
    stage_dir = ctx["stage_dir"]
    write_jsonl(stage_dir / "records.jsonl", rows)
    dump_json(stage_dir / "sources.json", sources)
    dump_json(stage_dir / "queries.json", queries)
    dump_json(stage_dir / "join-report.json", join_report)
    dump_json(stage_dir / "field-mapping.json", field_mapping)
    return {"record_count": len(rows), "sources": sources, "queries": queries,
            "joins": join_report, "field_mapping": field_mapping,
            "artifacts": {"records": "records.jsonl", "sources": "sources.json",
                          "queries": "queries.json", "joins": "join-report.json"}}


def none_if_missing(value, tokens):
    if value is None or value is pd.NA:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return None if stripped in tokens else stripped
    return value


def write_jsonl(path, rows):
    text = "".join(json.dumps(clean_json(row), ensure_ascii=False, sort_keys=True,
                              allow_nan=False) + "\n" for row in rows)
    atomic_write(path, text)


def read_jsonl(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]
    except (OSError, json.JSONDecodeError) as exc:
        raise StageError("cache_invalid", f"Cannot read JSONL {path}: {exc}") from exc


def ledger_entry(rule_id, action, record, column=None, before=None, after=None, reason=None):
    return {"rule_id": rule_id, "action": action, "record_id": record["record_id"],
            "source_refs": record["source_refs"], "column": column,
            "before": before, "after": after, "reason": reason}


def numeric_filter_threshold(value, rule_id, op):
    if value is None or isinstance(value, bool):
        raise StageError("task_contract_failure",
                         f"Invalid filter {rule_id}: operator {op} requires a numeric threshold; got {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise StageError("task_contract_failure",
                         f"Invalid filter {rule_id}: operator {op} requires a numeric threshold; got {value!r}") from exc
    if not math.isfinite(number):
        raise StageError("task_contract_failure",
                         f"Invalid filter {rule_id}: numeric threshold must be finite; got {value!r}")
    return number


def run_clean(ctx):
    plan = ctx["plan"]
    records = read_jsonl(ctx["stage_paths"]["import"] / "records.jsonl")
    rules = plan.get("cleaning", {})
    required = rules.get("required_fields", [])
    available = set().union(*(r["values"].keys() for r in records)) if records else set()
    # Zero-row queries still have an imported schema; an explicitly allowed empty table is not a missing-column error.
    for mapping in ctx["import_result"]["field_mapping"].values():
        available.update(mapping)
    missing_columns = sorted(set(required) - available)
    if missing_columns:
        raise StageError("required_field_missing", f"Required canonical fields absent: {missing_columns}")
    ledger, changes = [], []
    # Declared unit conversions are checked against the data dictionary, never inferred from values.
    for rule in rules.get("unit_conversions", []):
        rid, column = rule.get("rule_id", "unit_conversion"), rule["column"]
        factor = rule.get("factor")
        if not isinstance(factor, (int, float)) or factor == 0:
            raise StageError("task_contract_failure", f"Invalid unit factor for {column}")
        matched = 0
        for source in ctx["import_result"]["sources"].values():
            declared = source["data_dictionary"].get(column, {})
            if declared:
                actual_unit = declared.get("unit")
                if actual_unit != rule["from_unit"]:
                    raise StageError("unit_conflict", f"Unit conflict for {column}: dictionary={actual_unit}, rule={rule['from_unit']}")
                matched += 1
        if not matched:
            raise StageError("unit_conflict", f"No data-dictionary unit confirms conversion for {column}")
        count = 0
        for rec in records:
            value = rec["values"].get(column)
            if value is not None:
                try:
                    converted = float(value) * factor
                except (TypeError, ValueError) as exc:
                    raise StageError("data_issue", f"Non-numeric unit value at {rec['record_id']}:{column}") from exc
                rec["values"][column] = converted
                ledger.append(ledger_entry(rid, "unit_convert", rec, column, value, converted,
                                           f"{rule['from_unit']}->{rule['to_unit']};factor={factor}"))
                count += 1
        changes.append({"rule_id": rid, "action": "unit_convert", "column": column, "count": count,
                        "from_unit": rule["from_unit"], "to_unit": rule["to_unit"], "factor": factor})
    # Numeric typing: declared missing tokens stay missing; other invalid values fail unless explicitly downgraded.
    types = {}
    for source in ctx["import_result"]["field_mapping"].values():
        for column, spec in source.items():
            if isinstance(spec, dict) and spec.get("type"):
                if column in types and types[column] != spec["type"]:
                    raise StageError("task_contract_failure", f"Conflicting declared types for {column}")
                types[column] = spec["type"]
    for rec in records:
        for column, kind in types.items():
            value = rec["values"].get(column)
            if value is None or kind != "numeric":
                continue
            try:
                rec["values"][column] = float(value)
            except (TypeError, ValueError) as exc:
                if rules.get("invalid_numeric") == "to_missing":
                    rec["values"][column] = None
                    ledger.append(ledger_entry("invalid_numeric", "to_missing", rec, column, value, None, "explicit rule"))
                else:
                    raise StageError("data_issue", f"Invalid numeric value at {rec['record_id']}:{column}: {value}") from exc
    rows_after_numeric_typing = sum(not r.get("exclusion_reasons") for r in records)
    # Filters compare cleaned canonical values. Numeric thresholds therefore use the post-conversion unit.
    supported_filter_ops = {"eq", "ne", "in", "gte", "lte", "gt", "lt"}
    ordered_filter_ops = {"gte", "lte", "gt", "lt"}
    for rule in rules.get("filters", []):
        rid, column, op, expected = rule.get("rule_id", "filter"), rule.get("column"), rule.get("op"), rule.get("value")
        if not isinstance(op, str) or op not in supported_filter_ops:
            raise StageError("task_contract_failure", f"Unknown filter operator for {rid}: {op!r}")
        if column not in available:
            raise StageError("required_field_missing", f"Filter {rid} requires absent canonical column: {column}")
        numeric_column = types.get(column) == "numeric"
        if op in ordered_filter_ops and not numeric_column:
            raise StageError("task_contract_failure",
                             f"Invalid filter {rid}: operator {op} requires a declared numeric column; got {column}")
        comparison_expected = expected
        if op == "in":
            if not isinstance(expected, list):
                raise StageError("task_contract_failure", f"Invalid filter {rid}: operator in requires a JSON array threshold")
            if numeric_column:
                comparison_expected = [numeric_filter_threshold(v, rid, op) for v in expected]
        elif numeric_column:
            comparison_expected = numeric_filter_threshold(expected, rid, op)
        source_fields = {}
        units = set()
        for sid, mapping in ctx["import_result"]["field_mapping"].items():
            if column not in mapping:
                continue
            spec = mapping[column]
            source_fields[sid] = spec.get("source_name", column) if isinstance(spec, dict) else column
            if isinstance(spec, dict) and spec.get("unit"):
                units.add(spec["unit"])
        for change in changes:
            if change.get("column") == column and change.get("action") == "unit_convert":
                units = {change["to_unit"]}
        threshold_unit = "/".join(sorted(units)) if units else None
        eligible_before = sum(not r.get("exclusion_reasons") for r in records)
        count, newly_excluded = 0, 0
        for rec in records:
            value = rec["values"].get(column)
            # Missing numeric values never satisfy eq/ne/in or ordered numeric comparisons.
            if numeric_column and value is None:
                keep = False
            elif op == "eq":
                keep = value == comparison_expected
            elif op == "ne":
                keep = value != comparison_expected
            elif op == "in":
                keep = value in comparison_expected
            elif op == "gte":
                keep = value is not None and value >= comparison_expected
            elif op == "lte":
                keep = value is not None and value <= comparison_expected
            elif op == "gt":
                keep = value is not None and value > comparison_expected
            else:  # op == "lt"; all operators were validated before iterating over records.
                keep = value is not None and value < comparison_expected
            if not keep:
                if not rec.get("exclusion_reasons"):
                    newly_excluded += 1
                rec.setdefault("exclusion_reasons", []).append(rid)
                ledger.append(ledger_entry(rid, "exclude", rec, column, value, None, f"filter {op} {expected}"))
                count += 1
        eligible_after = sum(not r.get("exclusion_reasons") for r in records)
        changes.append({"rule_id": rid, "action": "exclude_filter", "column": column, "count": count,
                        "newly_excluded_rows": newly_excluded, "eligible_rows_before": eligible_before,
                        "eligible_rows_after": eligible_after, "operator": op, "threshold": expected,
                        "threshold_unit": threshold_unit, "value_field": f"values.{column}",
                        "source_fields": source_fields,
                        "comparison_stage": "after_unit_conversion_and_numeric_typing"})
    rows_after_filters = sum(not r.get("exclusion_reasons") for r in records)
    # Exact and key duplicates use raw evidence and deterministic source order.
    duplicate = rules.get("duplicates", {"action": "error"})
    action = duplicate.get("action", "error")
    keys = duplicate.get("keys", [])
    keys = [keys] if isinstance(keys, str) else keys
    seen, duplicates = {}, []
    for rec in records:
        if rec.get("exclusion_reasons"):
            continue
        raw_key_values = rec["raw_values"]
        if keys:
            if any(k not in raw_key_values for k in keys):
                raise StageError("required_field_missing", f"Duplicate key absent at {rec['record_id']}")
            key = ("keys", tuple(json.dumps(raw_key_values.get(k), sort_keys=True, ensure_ascii=False) for k in keys))
        else:
            key = ("exact", canonical_hash(raw_key_values))
        if key in seen:
            duplicates.append((rec, seen[key]))
        else:
            seen[key] = rec["record_id"]
    if duplicates and action == "error":
        raise StageError("data_issue", "Duplicate records require an explicit non-error rule",
                         {"duplicates": len(duplicates), "record_ids": [r["record_id"] for r, _ in duplicates[:20]]})
    if duplicates and action not in {"exclude_exact", "exclude_duplicate_keys", "keep_all"}:
        raise StageError("task_unsupported", f"Unsupported duplicate action: {action}")
    if action == "exclude_exact" and keys:
        raise StageError("task_contract_failure", "exclude_exact must not supply duplicate keys")
    if action == "exclude_duplicate_keys" and not keys:
        raise StageError("task_contract_failure", "exclude_duplicate_keys requires keys")
    if action != "keep_all":
        for rec, first in duplicates:
            rec.setdefault("exclusion_reasons", []).append("duplicate")
            ledger.append(ledger_entry("duplicate", "exclude", rec, reason=f"duplicate of {first}"))
        changes.append({"rule_id": "duplicate", "action": action, "count": len(duplicates), "keys": keys})
    rows_after_duplicates = sum(not r.get("exclusion_reasons") for r in records)
    # Explicit missing-value exclusions only; default is retain and let each analysis report missingness.
    for column in rules.get("exclude_if_missing", []):
        count = 0
        for rec in records:
            if not rec.get("exclusion_reasons") and rec["values"].get(column) is None:
                rec.setdefault("exclusion_reasons", []).append(f"missing:{column}")
                ledger.append(ledger_entry("exclude_if_missing", "exclude", rec, column, rec["raw_values"].get(column), None))
                count += 1
        changes.append({"rule_id": f"missing:{column}", "action": "exclude", "column": column, "count": count})
    rows_after_exclude_if_missing = sum(not r.get("exclusion_reasons") for r in records)
    for rule in rules.get("range_checks", []):
        column, count = rule["column"], 0
        lower, upper = rule.get("min"), rule.get("max")
        action = rule.get("action", "flag")
        if action not in {"flag", "exclude", "error"}:
            raise StageError("task_contract_failure", f"Invalid range action: {action}")
        bad = []
        for rec in records:
            value = rec["values"].get(column)
            if value is None:
                continue
            invalid = (lower is not None and value < lower) or (upper is not None and value > upper)
            if invalid:
                bad.append(rec["record_id"])
                if action == "exclude" and not rec.get("exclusion_reasons"):
                    rec.setdefault("exclusion_reasons", []).append(rule.get("rule_id", "range"))
                ledger.append(ledger_entry(rule.get("rule_id", "range"), action, rec, column, value, value, "outside declared domain"))
                count += 1
        if bad and action == "error":
            raise StageError("data_issue", f"Domain range violation: {column}", {"record_ids": bad[:20]})
        changes.append({"rule_id": rule.get("rule_id", "range"), "action": action,
                        "column": column, "count": count})
    rows_after_range_checks = sum(not r.get("exclusion_reasons") for r in records)
    # Statistical outliers are flagged only, never automatically removed.
    for rule in rules.get("outlier_flags", []):
        column = rule["column"]
        vals = np.array([r["values"].get(column) for r in records if not r.get("exclusion_reasons") and r["values"].get(column) is not None], dtype=float)
        if len(vals) < 4:
            changes.append({"rule_id": rule.get("rule_id", "outlier"), "action": "flag", "column": column,
                            "count": 0, "reason": "fewer than four observations"})
            continue
        q1, q3 = np.percentile(vals, [25, 75])
        iqr = q3 - q1
        lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        count = 0
        for rec in records:
            value = rec["values"].get(column)
            if value is not None and (value < lower or value > upper):
                rec.setdefault("flags", []).append(f"outlier:{column}")
                ledger.append(ledger_entry(rule.get("rule_id", "outlier"), "flag", rec, column, value, value,
                                           f"1.5*IQR fences [{lower},{upper}]; retained"))
                count += 1
        changes.append({"rule_id": rule.get("rule_id", "outlier"), "action": "flag", "column": column,
                        "count": count, "fences": [float(lower), float(upper)]})
    missing = {}
    for column in sorted(available):
        missing[column] = sum(1 for r in records if not r.get("exclusion_reasons") and r["values"].get(column) is None)
    included = [r for r in records if not r.get("exclusion_reasons")]
    excluded = [r for r in records if r.get("exclusion_reasons")]
    for rec in records:
        rec["included"] = not rec.get("exclusion_reasons")
    row_counts = {"input_rows": len(records), "after_unit_conversion": len(records),
                  "after_numeric_typing": rows_after_numeric_typing, "after_filters": rows_after_filters,
                  "after_duplicates": rows_after_duplicates,
                  "after_exclude_if_missing": rows_after_exclude_if_missing,
                  "after_range_checks": rows_after_range_checks, "analysis_rows": len(included)}
    summary = {"input_rows": len(records), "analysis_rows": len(included), "excluded_rows": len(excluded),
               "missing_by_column": missing, "change_records": changes, "row_counts": row_counts,
               "ledger_rows": len(ledger), "policy": "missing values are retained unless explicitly excluded; outliers are flagged, not auto-deleted"}
    stage_dir = ctx["stage_dir"]
    write_jsonl(stage_dir / "cleaned.jsonl", records)
    write_jsonl(stage_dir / "ledger.jsonl", ledger)
    dump_json(stage_dir / "summary.json", summary)
    return {"summary": summary, "artifacts": {"cleaned": "cleaned.jsonl", "ledger": "ledger.jsonl", "summary": "summary.json"}}


def scipy_stats():
    try:
        from scipy import stats
        return stats
    except ImportError as exc:
        raise StageError("task_unsupported", "SciPy is required for the requested inference") from exc


def numeric_values(records, column):
    values, missing, ids = [], 0, []
    for rec in records:
        value = rec["values"].get(column)
        if value is None:
            missing += 1
        else:
            try:
                values.append(float(value))
                ids.append(rec["record_id"])
            except (TypeError, ValueError) as exc:
                raise StageError("data_issue", f"Analysis column is not numeric: {column} at {rec['record_id']}") from exc
    return np.array(values, dtype=float), missing, ids


def describe(values):
    values = np.asarray(values, dtype=float)
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "median": None, "min": None, "max": None,
                "q1": None, "q3": None, "se": None, "ci95": None,
                "ci95_status": "undefined: no observations"}
    sd = float(np.std(values, ddof=1)) if n >= 2 else None
    mean = float(np.mean(values))
    se = sd / math.sqrt(n) if sd is not None else None
    ci = None
    reason = None
    if n >= 2 and se is not None:
        stats = scipy_stats()
        half = float(stats.t.ppf(0.975, n - 1) * se)
        ci = [mean - half, mean + half]
    else:
        reason = "undefined: sample SD and t interval require n>=2"
    return {"n": n, "mean": mean, "sd": sd, "median": float(np.median(values)),
            "min": float(np.min(values)), "max": float(np.max(values)),
            "q1": float(np.percentile(values, 25)), "q3": float(np.percentile(values, 75)),
            "se": se, "ci95": ci, "ci95_status": "reported" if ci else reason}


def common_analysis(spec, records, excluded_count):
    return {"analysis_id": spec["analysis_id"], "kind": spec["kind"],
            "question": spec.get("question", ""), "status": "complete",
            "input_rows_after_cleaning": len(records), "excluded_before_analysis": excluded_count,
            "method": None, "n": None, "missing": None, "record_ids": [],
            "effect_size": None, "ci95": None, "uncertainty": []}


def unsupported(result, reason, descriptive=None):
    result["status"] = "unsupported"
    result["method"] = "descriptive_only"
    result["uncertainty"].append(reason)
    if descriptive is not None:
        result["descriptive"] = descriptive
    return result


def ols_design_diagnostics(x, residual, record_ids):
    """Bounded OLS diagnostics; these never change estimates or delete observations."""
    n, p = x.shape
    mse = float(residual @ residual) / (n - p)
    inverse = np.linalg.inv(x.T @ x)
    leverage = np.sum((x @ inverse) * x, axis=1)
    one_minus_h = np.clip(1 - leverage, 1e-12, None)
    studentized = residual / (math.sqrt(mse) * np.sqrt(one_minus_h))
    cooks = (residual ** 2 / (p * mse)) * (leverage / one_minus_h ** 2)
    leverage_limit, cook_limit = 2 * p / n, 4 / n
    high_leverage = [record_ids[i] for i in np.flatnonzero(leverage > leverage_limit)]
    influential = [record_ids[i] for i in np.flatnonzero(cooks > cook_limit)]
    squared = residual ** 2
    aux_fitted = x @ np.linalg.lstsq(x, squared, rcond=None)[0]
    aux_centered = squared - np.mean(squared)
    aux_total = float(aux_centered @ aux_centered)
    if aux_total > 0:
        aux_residual = squared - aux_fitted
        aux_r2 = max(0.0, min(1.0, 1 - float(aux_residual @ aux_residual) / aux_total))
        lm = float(n * aux_r2)
        bp = {"test": "Breusch-Pagan auxiliary regression of squared residuals on the declared design",
              "status": "estimated", "statistic": lm, "df": p - 1,
              "p_value": float(scipy_stats().chi2.sf(lm, p - 1)), "alpha": 0.05}
        bp["flagged_at_alpha"] = bool(bp["p_value"] < 0.05)
    else:
        bp = {"test": "Breusch-Pagan auxiliary regression of squared residuals on the declared design",
              "status": "not_estimable", "statistic": None, "df": p - 1, "p_value": None,
              "flagged_at_alpha": False, "reason": "Squared residuals have zero variance."}
    bp["limitation"] = "A diagnostic flag does not select another model; conventional OLS coefficient SE/CI assume homoskedastic independent errors."
    dw = float(np.sum(np.diff(residual) ** 2) / np.sum(residual ** 2)) if n > 1 else None
    return bp, {
        "leverage_threshold": leverage_limit, "cooks_distance_threshold": cook_limit,
        "high_leverage_record_ids": high_leverage, "influential_record_ids": influential,
        "high_leverage_count": len(high_leverage), "influential_count": len(influential),
        "max_leverage": float(np.max(leverage)),
        "max_leverage_record_id": record_ids[int(np.argmax(leverage))],
        "max_cooks_distance": float(np.max(cooks)),
        "max_cooks_distance_record_id": record_ids[int(np.argmax(cooks))],
        "max_abs_studentized_residual": float(np.max(np.abs(studentized))),
        "limitation": "Screening only; flagged observations remain in the fit and require substantive review, not automatic deletion."
    }, {
        "design": "independent",
        "durbin_watson_in_record_order": dw,
        "limitation": "No statistic proves independence. Conventional OLS SE/CI require independent errors; Durbin-Watson is descriptive for meaningful record order and does not diagnose clustering or repeated measures."
    }


def run_one_analysis(spec, records, excluded_count):
    kind = spec["kind"]
    result = common_analysis(spec, records, excluded_count)
    if kind == "descriptive":
        columns = spec.get("columns", [])
        group_by = spec.get("group_by", [])
        output = {}
        all_ids, total_missing = set(), 0
        for column in columns:
            values, missing, ids = numeric_values(records, column)
            total_missing += missing
            all_ids.update(ids)
            item = {"overall": describe(values), "groups": {}}
            if group_by:
                if len(group_by) != 1:
                    raise StageError("task_unsupported", "Descriptive grouping currently accepts one group column")
                group = group_by[0]
                levels = sorted({str(r["values"].get(group)) for r in records if r["values"].get(group) is not None})
                for level in levels:
                    subset = [r for r in records if str(r["values"].get(group)) == level]
                    vals, miss, _ = numeric_values(subset, column)
                    item["groups"][level] = dict(describe(vals), missing=miss)
            output[column] = item
        result.update({"method": "sample descriptive statistics; SD uses n-1; CI is two-sided Student-t mean interval",
                       "n": len(records), "missing": total_missing, "record_ids": sorted(all_ids),
                       "columns": output})
        return result
    if kind == "group_comparison":
        outcome, group = spec["outcome"], spec["group"]
        levels = sorted({str(r["values"].get(group)) for r in records if r["values"].get(group) is not None})
        groups, descriptive, all_ids, missing = {}, {}, set(), 0
        for level in levels:
            subset = [r for r in records if str(r["values"].get(group)) == level]
            vals, miss, ids = numeric_values(subset, outcome)
            groups[level], descriptive[level] = vals, dict(describe(vals), missing=miss)
            all_ids.update(ids)
            missing += miss
        result.update({"outcome": outcome, "group": group, "groups": levels, "descriptive": descriptive,
                       "n": sum(len(v) for v in groups.values()), "missing": missing,
                       "record_ids": sorted(all_ids), "design": spec.get("design", "independent")})
        if spec.get("design", "independent") != "independent":
            return unsupported(result, "Only independent-group comparison is implemented; paired/repeated design was not analysed.")
        test = spec.get("test", "welch" if len(levels) == 2 else "anova")
        assumptions = {}
        stats = scipy_stats()
        for level, vals in groups.items():
            if 3 <= len(vals) <= 5000 and np.std(vals, ddof=1) > 0:
                assumptions[f"shapiro:{level}"] = {"statistic": float(stats.shapiro(vals).statistic),
                                                   "p_value": float(stats.shapiro(vals).pvalue)}
            else:
                assumptions[f"shapiro:{level}"] = {"status": "not_estimable", "reason": "n outside 3..5000 or zero variance"}
        if test == "welch":
            if len(levels) != 2:
                return unsupported(result, "Welch test requires exactly two groups.", descriptive)
            if any(len(v) < 2 for v in groups.values()):
                return unsupported(result, "Welch inference requires at least two numeric observations per group.", descriptive)
            a, b = groups[levels[0]], groups[levels[1]]
            va, vb = np.var(a, ddof=1), np.var(b, ddof=1)
            se2 = va / len(a) + vb / len(b)
            if se2 <= 0:
                return unsupported(result, "Welch statistic, effect interval and df are undefined with zero pooled standard error.", descriptive)
            test_result = stats.ttest_ind(a, b, equal_var=False)
            df = se2 ** 2 / ((va / len(a)) ** 2 / (len(a) - 1) + (vb / len(b)) ** 2 / (len(b) - 1))
            difference = float(np.mean(a) - np.mean(b))
            half = float(stats.t.ppf(0.975, df) * math.sqrt(se2))
            result.update({"method": "Welch two-sided independent t-test", "statistic": float(test_result.statistic),
                           "df": float(df), "p_value": float(test_result.pvalue), "effect_size": {"mean_difference": difference},
                           "ci95": {"mean_difference": [difference - half, difference + half]}, "assumptions": assumptions,
                           "contrast": f"{levels[0]} minus {levels[1]}"})
            return result
        if test == "mannwhitney":
            if len(levels) != 2:
                return unsupported(result, "Mann-Whitney test requires exactly two groups.", descriptive)
            if any(len(v) < 1 for v in groups.values()):
                return unsupported(result, "Mann-Whitney requires a numeric observation in each group.", descriptive)
            a, b = groups[levels[0]], groups[levels[1]]
            test_result = stats.mannwhitneyu(a, b, alternative="two-sided")
            effect = 2 * float(test_result.statistic) / (len(a) * len(b)) - 1
            result.update({"method": "Two-sided Mann-Whitney U test", "statistic": float(test_result.statistic),
                           "p_value": float(test_result.pvalue), "effect_size": {"rank_biserial": effect},
                           "ci95": None, "ci95_status": "not reported: no distribution-free rank-biserial CI implemented",
                           "assumptions": assumptions})
            return result
        if test in {"anova", "kruskal"}:
            if len(levels) < 2 or any(len(v) == 0 for v in groups.values()):
                return unsupported(result, "At least two nonempty observed groups are required.", descriptive)
            if test == "anova" and sum(len(v) for v in groups.values()) <= len(levels):
                return unsupported(result, "ANOVA residual degrees of freedom must be positive.", descriptive)
            values = list(groups.values())
            test_result = stats.f_oneway(*values) if test == "anova" else stats.kruskal(*values)
            if not math.isfinite(float(test_result.statistic)) or not math.isfinite(float(test_result.pvalue)):
                return unsupported(result, f"{test} produced a non-finite omnibus statistic; descriptive results are retained.", descriptive)
            if test == "anova":
                grand = np.mean(np.concatenate(values))
                ss_between = sum(len(v) * (np.mean(v) - grand) ** 2 for v in values)
                ss_total = sum(np.sum((v - grand) ** 2) for v in values)
                effect = float(ss_between / ss_total) if ss_total > 0 else None
                method, effect_name = "One-way ANOVA", "eta_squared"
            else:
                n_total = sum(len(v) for v in values)
                effect = float((test_result.statistic - len(values) + 1) / (n_total - len(values))) if n_total > len(values) else None
                method, effect_name = "Kruskal-Wallis test", "epsilon_squared"
            result.update({"method": method, "statistic": float(test_result.statistic), "p_value": float(test_result.pvalue),
                           "effect_size": {effect_name: effect}, "ci95": None,
                           "ci95_status": "not reported: omnibus effect interval is not implemented", "assumptions": assumptions})
            return result
        return unsupported(result, f"Requested test is not implemented: {test}", descriptive)
    if kind == "correlation":
        xcol, ycol = spec["x"], spec["y"]
        pairs, missing, ids = [], 0, []
        for rec in records:
            x, y = rec["values"].get(xcol), rec["values"].get(ycol)
            if x is None or y is None:
                missing += 1
                continue
            pairs.append((float(x), float(y)))
            ids.append(rec["record_id"])
        n = len(pairs)
        result.update({"n": n, "missing": missing, "record_ids": ids, "x": xcol, "y": ycol,
                       "design": spec.get("design", "independent")})
        if spec.get("design", "independent") != "independent":
            return unsupported(result, "Only independent sampling units are analysed; paired, repeated, or clustered correlation was not analysed.", {"complete_pairs": n})
        if n < 3:
            return unsupported(result, "Correlation requires at least three complete pairs; available pairs are reported.", {"complete_pairs": n})
        x, y = np.array([p[0] for p in pairs]), np.array([p[1] for p in pairs])
        if np.std(x) == 0 or np.std(y) == 0:
            return unsupported(result, "Correlation is undefined for a zero-variance variable.", {"complete_pairs": n})
        method = spec.get("method", "pearson")
        stats = scipy_stats()
        test_result = stats.pearsonr(x, y) if method == "pearson" else stats.spearmanr(x, y) if method == "spearman" else None
        if test_result is None:
            return unsupported(result, f"Unsupported correlation method: {method}")
        r, p = float(test_result.statistic), float(test_result.pvalue)
        ci = None
        ci_status = "not reported: Spearman interval not implemented"
        if method == "pearson":
            if n >= 4 and abs(r) < 1:
                z = np.arctanh(r)
                half = 1.959963984540054 / math.sqrt(n - 3)
                ci = [float(np.tanh(z - half)), float(np.tanh(z + half))]
                ci_status = "Fisher-z 95% interval"
            else:
                ci_status = "undefined: Fisher-z requires n>=4 and |r|<1"
        result.update({"method": method, "statistic": r, "p_value": p, "effect_size": {"r" if method == "pearson" else "rho": r},
                       "ci95": {"correlation": ci} if ci else None, "ci95_status": ci_status})
        return result
    if kind == "linear_regression":
        outcome, predictors = spec["outcome"], spec.get("predictors", [])
        if not predictors:
            return unsupported(result, "No predictors specified")
        selected, missing, ids = [], 0, []
        for rec in records:
            vals = [rec["values"].get(c) for c in [outcome] + predictors]
            if any(v is None for v in vals):
                missing += 1
                continue
            try:
                selected.append([float(v) for v in vals])
                ids.append(rec["record_id"])
            except (TypeError, ValueError) as exc:
                return unsupported(result, f"Categorical predictors require prior explicit encoding; failure at {rec['record_id']}")
        n = len(selected)
        result.update({"n": n, "missing": missing, "record_ids": ids, "outcome": outcome, "predictors": predictors,
                       "design": spec.get("design", "independent")})
        if spec.get("design", "independent") != "independent":
            return unsupported(result, "OLS here supports independent sampling units only; paired, repeated, or clustered error structures require a design-appropriate analysis not implemented in this Skill.")
        p = len(predictors) + 1
        if n <= p:
            return unsupported(result, f"OLS needs n>{p} including intercept; observed n={n}")
        array = np.array(selected)
        y, x = array[:, 0], np.column_stack([np.ones(n), array[:, 1:]])
        if np.linalg.matrix_rank(x) < p:
            return unsupported(result, "Design matrix is rank deficient; no generalized-inverse fit was substituted")
        beta = np.linalg.lstsq(x, y, rcond=None)[0]
        residual = y - x @ beta
        df = n - p
        sse = float(residual @ residual)
        if sse <= 0:
            return unsupported(result, "Zero residual variance leaves coefficient standard errors undefined",
                               {"fitted_n": n})
        covariance = np.linalg.inv(x.T @ x) * (sse / df)
        se = np.sqrt(np.diag(covariance))
        stats = scipy_stats()
        critical = float(stats.t.ppf(0.975, df))
        coefficients = {}
        for index, name in enumerate(["intercept"] + predictors):
            coefficients[name] = {"estimate": float(beta[index]), "se": float(se[index]),
                                  "t": float(beta[index] / se[index]), "p_value": float(2 * stats.t.sf(abs(beta[index] / se[index]), df)),
                                  "ci95": [float(beta[index] - critical * se[index]), float(beta[index] + critical * se[index])]}
        centered = y - np.mean(y)
        sst = float(centered @ centered)
        r2 = 1 - sse / sst if sst > 0 else None
        heteroskedasticity, influence, independence = ols_design_diagnostics(x, residual, ids)
        result.update({"method": "Ordinary least squares with intercept; complete-case rows", "df_residual": df,
                       "coefficients": coefficients, "r_squared": r2,
                       "adjusted_r_squared": 1 - (1 - r2) * (n - 1) / df if r2 is not None else None,
                       "effect_size": {"coefficients": "per-unit unstandardized estimates"},
                       "ci95": {"coefficients": "two-sided Student-t intervals"},
                       "assumptions": {"design_rank": int(np.linalg.matrix_rank(x)),
                                       "condition_number": float(np.linalg.cond(x)),
                                       "residual_mean": float(np.mean(residual)),
                                       "heteroskedasticity": heteroskedasticity,
                                       "influence": influence,
                                       "independence": independence}})
        if heteroskedasticity.get("flagged_at_alpha"):
            result["uncertainty"].append("Breusch-Pagan diagnostic is below alpha=0.05; conventional homoskedastic OLS SE/CI may be misleading. No automatic model switch or robust-SE substitution was performed.")
        if influence["influential_count"]:
            result["uncertainty"].append(f"Cook's-distance screening flagged {influence['influential_count']} observation(s); they remain in the fit and require substantive review.")
        return result
    return unsupported(result, f"Unsupported analysis kind: {kind}")


def run_analyze(ctx):
    plan = ctx["plan"]
    records = [r for r in read_jsonl(ctx["stage_paths"]["clean"] / "cleaned.jsonl") if r["included"]]
    excluded = ctx["clean_result"]["summary"]["excluded_rows"]
    results, errors = {}, []
    for spec in plan["analyses"]:
        try:
            result = run_one_analysis(spec, records, excluded)
            results[spec["analysis_id"]] = result
            if result["status"] == "unsupported":
                errors.append({"analysis_id": spec["analysis_id"], "category": "task_unsupported",
                               "message": result["uncertainty"][-1]})
        except StageError as exc:
            if exc.category in {"task_unsupported"}:
                results[spec["analysis_id"]] = unsupported(common_analysis(spec, records, excluded), exc.message)
                errors.append({"analysis_id": spec["analysis_id"], **exc.as_dict()})
            else:
                raise
    stage_dir = ctx["stage_dir"]
    dump_json(stage_dir / "analyses.json", results)
    return {"analyses": results, "analysis_issues": errors, "artifacts": {"analyses": "analyses.json"}}


def figure_unit(ctx, column):
    units = set()
    for source in ctx["import_result"]["sources"].values():
        spec = source["data_dictionary"].get(column, {})
        if spec.get("unit"):
            units.add(spec["unit"])
    for change in ctx["clean_result"]["summary"]["change_records"]:
        if change.get("column") == column and change.get("action") == "unit_convert":
            units = {change["to_unit"]}
    return "/".join(sorted(units))


def run_visualize(ctx, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator
    plt.rcParams.update({"svg.hashsalt": "lineage-analysis", "figure.dpi": 120,
                         "axes.spines.top": False, "axes.spines.right": False})
    records = [r for r in read_jsonl(ctx["stage_paths"]["clean"] / "cleaned.jsonl") if r["included"]]
    figures, issues = {}, []
    figure_root = output / "figures"
    figure_root.mkdir(parents=True, exist_ok=True)
    for spec in ctx["plan"]["figures"]:
        fid, kind = spec["figure_id"], spec["kind"]
        plot_records = []
        units, aggregation, error_definition = {}, "none", "none"
        try:
            if os.environ.get("SCI_FAIL_OPTIONAL") == f"figure:{fid}":
                raise StageError("tool_failure", f"Injected optional figure failure: {fid}")
            fig, ax = plt.subplots(figsize=(7.2, 4.8))
            title = spec.get("title", fid)
            caption = ""
            if kind == "histogram":
                column = spec["column"]
                vals, missing, ids = numeric_values(records, column)
                if len(vals) == 0:
                    raise StageError("data_issue", f"No numeric values for {fid}")
                bins = int(spec.get("bins", 10))
                ax.hist(vals, bins=bins, color="#4472C4", edgecolor="white")
                ax.set_xlabel(f"{column} ({figure_unit(ctx, column)})" if figure_unit(ctx, column) else column)
                ax.set_ylabel("Count")
                ax.yaxis.set_major_locator(MaxNLocator(integer=True))
                plot_records = [{"record_id": r["record_id"], column: r["values"].get(column)}
                                for r in records if r["values"].get(column) is not None]
                caption = f"Histogram of {column}; n={len(vals)} complete observations; missing={missing}; bins={bins}; no aggregation."
                units = {"x": figure_unit(ctx, column) or "source units (not specified)", "y": "count"}
                aggregation, error_definition = "count per histogram bin", "none"
            elif kind == "box":
                xcol, ycol = spec["x"], spec["y"]
                levels = sorted({str(r["values"].get(xcol)) for r in records if r["values"].get(xcol) is not None})
                values = []
                for level in levels:
                    subset = [r for r in records if str(r["values"].get(xcol)) == level]
                    vals, _, _ = numeric_values(subset, ycol)
                    values.append(vals)
                    plot_records.extend({"record_id": r["record_id"], xcol: level, ycol: r["values"].get(ycol)}
                                        for r in subset if r["values"].get(ycol) is not None)
                if not values or sum(len(v) for v in values) == 0:
                    raise StageError("data_issue", f"No plottable values for {fid}")
                ax.boxplot(values, tick_labels=levels, showmeans=True)
                for i, vals in enumerate(values, 1):
                    jitter = np.linspace(-0.06, 0.06, len(vals)) if len(vals) > 1 else np.array([0.0])
                    ax.scatter(i + jitter, vals, s=12, alpha=0.55, color="#222222", zorder=3)
                ax.set_xlabel(xcol)
                ax.set_ylabel(f"{ycol} ({figure_unit(ctx, ycol)})" if figure_unit(ctx, ycol) else ycol)
                caption = f"Boxplot of {ycol} by {xcol}; points are individual retained observations; n={sum(len(v) for v in values)}; box uses quartiles and 1.5*IQR whiskers; no rows removed by plotting."
                units = {"x": "categorical", "y": figure_unit(ctx, ycol) or "source units (not specified)"}
                aggregation, error_definition = "quartiles plus individual observations", "1.5*IQR whiskers; not confidence intervals"
            elif kind == "scatter":
                xcol, ycol = spec["x"], spec["y"]
                for r in records:
                    x, y = r["values"].get(xcol), r["values"].get(ycol)
                    if x is not None and y is not None:
                        plot_records.append({"record_id": r["record_id"], xcol: x, ycol: y})
                if not plot_records:
                    raise StageError("data_issue", f"No complete pairs for {fid}")
                ax.scatter([float(r[xcol]) for r in plot_records], [float(r[ycol]) for r in plot_records],
                           s=24, alpha=0.7, color="#4472C4")
                ax.set_xlabel(f"{xcol} ({figure_unit(ctx, xcol)})" if figure_unit(ctx, xcol) else xcol)
                ax.set_ylabel(f"{ycol} ({figure_unit(ctx, ycol)})" if figure_unit(ctx, ycol) else ycol)
                caption = f"Scatterplot of {ycol} versus {xcol}; n={len(plot_records)} complete pairs; each point is one retained record; no aggregation or error bars."
                units = {"x": figure_unit(ctx, xcol) or "source units (not specified)",
                         "y": figure_unit(ctx, ycol) or "source units (not specified)"}
                aggregation, error_definition = "none; individual complete pairs", "none"
            elif kind == "bar":
                xcol, ycol, error = spec["x"], spec["y"], spec.get("error", "ci95")
                if error not in {"ci95", "sd", "sem", "none"}:
                    raise StageError("task_contract_failure", f"Unsupported error definition: {error}")
                levels = sorted({str(r["values"].get(xcol)) for r in records if r["values"].get(xcol) is not None})
                means, errors, ns = [], [], []
                for level in levels:
                    subset = [r for r in records if str(r["values"].get(xcol)) == level]
                    vals, miss, ids = numeric_values(subset, ycol)
                    d = describe(vals)
                    if not d["n"]:
                        raise StageError("data_issue", f"No values for group {level}")
                    if error == "ci95" and d["ci95"] is None:
                        raise StageError("task_unsupported", f"CI error bar undefined for group {level}")
                    err = ((d["ci95"][1] - d["ci95"][0]) / 2 if error == "ci95" else
                           d["sd"] if error == "sd" else d["se"] if error == "sem" else 0)
                    means.append(d["mean"])
                    errors.append(err)
                    ns.append(d["n"])
                    plot_records.append({"group": level, "n": d["n"], "mean": d["mean"],
                                         "error": err, "error_definition": error,
                                         "ci95_low": d["ci95"][0] if d["ci95"] else None,
                                         "ci95_high": d["ci95"][1] if d["ci95"] else None,
                                         "record_ids": ";".join(ids)})
                colors = [plt.get_cmap("tab10")(i % 10) for i in range(len(levels))]
                ax.bar(levels, means, yerr=errors if error != "none" else None, capsize=4,
                       color=colors, alpha=0.85)
                ax.set_xlabel(xcol)
                ax.set_ylabel(f"Mean {ycol} ({figure_unit(ctx, ycol)})" if figure_unit(ctx, ycol) else f"Mean {ycol}")
                caption = f"Mean {ycol} by {xcol}; group n={dict(zip(levels, ns))}; error bars={error}; aggregation uses retained complete numeric observations."
                units = {"x": "categorical", "y": figure_unit(ctx, ycol) or "source units (not specified)"}
                aggregation, error_definition = "group arithmetic mean", error
            else:
                raise StageError("task_unsupported", f"Unsupported figure kind: {kind}")
            ax.set_title(title)
            fig.tight_layout()
            data_path = figure_root / f"{fid}.plot-data.csv"
            pd.DataFrame(plot_records).to_csv(data_path, index=False, lineterminator="\n")
            png_path, svg_path = figure_root / f"{fid}.png", figure_root / f"{fid}.svg"
            fig.savefig(png_path, metadata={"Software": "lineage-analysis"})
            fig.savefig(svg_path, metadata={"Date": None, "Creator": "lineage-analysis"})
            plt.close(fig)
            figures[fid] = {"figure_id": fid, "kind": kind, "status": "complete", "title": title,
                            "caption": caption, "png": f"figures/{fid}.png", "svg": f"figures/{fid}.svg",
                            "plot_data": f"figures/{fid}.plot-data.csv", "plot_data_sha256": sha256_file(data_path),
                            "png_sha256": sha256_file(png_path), "svg_sha256": sha256_file(svg_path),
                            "source_analysis_table_sha256": sha256_file(ctx["stage_paths"]["clean"] / "cleaned.jsonl"),
                            "units": units, "aggregation": aggregation, "error_definition": error_definition,
                            "record_count": len(plot_records)}
        except Exception as exc:
            if "fig" in locals():
                plt.close("all")
            error = exc if isinstance(exc, StageError) else StageError("tool_failure", str(exc))
            figures[fid] = {"figure_id": fid, "kind": kind, "status": "failed", "error": error.as_dict("visualize")}
            issues.append({"figure_id": fid, **error.as_dict()})
    dump_json(ctx["stage_dir"] / "figures.json", figures)
    return {"figures": figures, "figure_issues": issues, "artifacts": {"figures": "figures.json"}}


def fmt(value):
    if value is None:
        return "not estimable"
    if isinstance(value, float):
        return f"{value:.10g}"
    if isinstance(value, (dict, list)):
        return json.dumps(clean_json(value), ensure_ascii=False, sort_keys=True)
    return str(value)


def analysis_csv_rows(analyses):
    rows = []
    for aid, a in analyses.items():
        base = {"analysis_id": aid, "kind": a.get("kind"), "status": a.get("status"),
                "method": a.get("method"), "n": a.get("n"), "missing": a.get("missing"),
                "statistic": a.get("statistic"), "df": a.get("df"), "p_value": a.get("p_value"),
                "effect_size": json.dumps(clean_json(a.get("effect_size")), ensure_ascii=False, sort_keys=True),
                "ci95": json.dumps(clean_json(a.get("ci95")), ensure_ascii=False, sort_keys=True)}
        rows.append(base)
        if a.get("kind") == "descriptive":
            for column, item in a.get("columns", {}).items():
                for group, d in [("overall", item["overall"])] + list(item.get("groups", {}).items()):
                    rows.append({"analysis_id": aid, "kind": "descriptive_detail", "status": a["status"],
                                 "method": column, "group": group, **{k: d.get(k) for k in ("n", "mean", "sd", "median", "min", "max", "se")}})
    return rows


def render_report(canonical, case, task_text):
    lines = [f"# {case.get('report_title', 'Scientific data analysis report')}", "",
             f"- Case ID: `{canonical['case_id']}`", f"- Run status: **{canonical['status']}**",
             f"- Run ID / revision: `{canonical['run']['run_id']}` / `{canonical['run']['revision']}`", "",
             "## Task", "", task_text.strip(), "", "## Inputs and field semantics", "",
             "| Source | Path | SHA-256 | Rows |", "|---|---|---|---:|"]
    for sid, source in canonical.get("sources", {}).items():
        lines.append(f"| {sid} | {source.get('path', '')} | {source.get('sha256', '')} | {source.get('rows', '')} |")
    if canonical.get("queries"):
        lines.extend(["", "### Read-only SQLite queries", ""])
        for sid, query in canonical["queries"].items():
            lines.extend([f"Source `{sid}`; rows returned: {query['rows']}; bound: {query['row_limit']}.", "",
                          "```sql", query["executed_sql"], "```", ""])
    lines.extend(["", "## Cleaning and sample inclusion", ""])
    cleaning = canonical.get("cleaning", {})
    if cleaning:
        lines.extend([f"Input rows: **{cleaning['input_rows']}**; retained for analysis: **{cleaning['analysis_rows']}**; excluded: **{cleaning['excluded_rows']}**.", "",
                      f"Policy: {cleaning['policy']}. Row-level decisions and original source locations are in `cleaning-ledger.csv`.", "",
                      "| Rule | Action | Column | Count |", "|---|---|---|---:|"])
        for change in cleaning.get("change_records", []):
            lines.append(f"| {change.get('rule_id')} | {change.get('action')} | {change.get('column', '')} | {change.get('count', 0)} |")
            if change.get("action") == "exclude_filter":
                unit = f" {change['threshold_unit']}" if change.get("threshold_unit") else ""
                lines.append(f"Filter `{change['rule_id']}` compared `{change['value_field']}` after unit conversion and numeric typing: "
                             f"`{change['operator']} {fmt(change.get('threshold'))}{unit}`; source fields {fmt(change.get('source_fields', {}))}; "
                             f"eligible rows {change.get('eligible_rows_before')}→{change.get('eligible_rows_after')}.")
        if cleaning.get("row_counts"):
            lines.extend(["", "Row counts by cleaning step: " + fmt(cleaning["row_counts"])])
        lines.extend(["", "Missing values by retained column: " + fmt(cleaning.get("missing_by_column", {}))])
    else:
        lines.append("Cleaning has not completed; no cleaning result is claimed.")
    lines.extend(["", "## Statistical results", ""])
    if canonical.get("analyses"):
        for aid, a in canonical["analyses"].items():
            lines.extend([f"### {aid}", "", f"- Status: **{a['status']}**; method: {a.get('method')}",
                          f"- n: **{fmt(a.get('n'))}**; missing: **{fmt(a.get('missing'))}**; excluded before analysis: **{a.get('excluded_before_analysis', 0)}**"])
            if a.get("statistic") is not None:
                lines.append(f"- Statistic: **{fmt(a['statistic'])}**" +
                             (f"; df = **{fmt(a['df'])}**" if a.get("df") is not None else "") +
                             (f"; p = **{fmt(a.get('p_value'))}**" if a.get("p_value") is not None else ""))
            lines.append(f"- Effect size: {fmt(a.get('effect_size'))}; 95% interval: {fmt(a.get('ci95'))}")
            if a.get("ci95_status"):
                lines.append(f"- Interval definition/status: {a['ci95_status']}")
            for column, item in a.get("columns", {}).items():
                lines.extend(["", f"Descriptive results for `{column}` (SD uses n−1):", "",
                              "| Group | n | Mean | SD | Median | Min | Max | Mean 95% CI |", "|---|---:|---:|---:|---:|---:|---:|---|"])
                for group, d in [("overall", item["overall"])] + list(item.get("groups", {}).items()):
                    lines.append(f"| {group} | {d['n']} | {fmt(d['mean'])} | {fmt(d['sd'])} | {fmt(d['median'])} | {fmt(d['min'])} | {fmt(d['max'])} | {fmt(d['ci95'])} |")
            if a.get("descriptive") and a["kind"] == "group_comparison":
                lines.extend(["", "| Group | n | Mean | SD | Median |", "|---|---:|---:|---:|---:|"])
                for group, d in a["descriptive"].items():
                    lines.append(f"| {group} | {d['n']} | {fmt(d['mean'])} | {fmt(d['sd'])} | {fmt(d['median'])} |")
            if a.get("coefficients"):
                lines.extend(["", "| Term | Estimate | SE | t | p | 95% CI |", "|---|---:|---:|---:|---:|---|"])
                for term, c in a["coefficients"].items():
                    lines.append(f"| {term} | {fmt(c['estimate'])} | {fmt(c['se'])} | {fmt(c['t'])} | {fmt(c['p_value'])} | {fmt(c['ci95'])} |")
                assumptions = a.get("assumptions", {})
                bp = assumptions.get("heteroskedasticity")
                if bp:
                    lines.append(f"Breusch-Pagan diagnostic: status={bp['status']}; LM={fmt(bp.get('statistic'))}; df={bp.get('df')}; p={fmt(bp.get('p_value'))}. This is a limitation check, not an automatic model switch.")
                influence = assumptions.get("influence")
                if influence:
                    lines.append(f"Influence screening: high-leverage n={influence['high_leverage_count']}; Cook's-distance flagged n={influence['influential_count']}; maximum Cook's D={fmt(influence['max_cooks_distance'])}. All observations remain in the fit.")
                independence = assumptions.get("independence")
                if independence:
                    lines.append(f"Independence limitation: Durbin-Watson in record order={fmt(independence.get('durbin_watson_in_record_order'))}; this does not establish independent errors or diagnose clustering/repeated measures.")
            for note in a.get("uncertainty", []):
                lines.append(f"- Limitation: {note}")
            lines.append("")
    else:
        lines.append("Statistical analysis has not completed; no numerical result is claimed.")
    lines.extend(["", "## Figures", ""])
    if canonical.get("figures"):
        for fid, figure in canonical["figures"].items():
            lines.append(f"### {fid}")
            if figure["status"] == "complete":
                lines.extend(["", f"![{figure['title']}]({figure['png']})", "", figure["caption"],
                              f"Editable vector: `{figure['svg']}`; exact plotting data: `{figure['plot_data']}`.", ""])
            else:
                lines.extend(["", f"Figure failed: {figure['error']['message']}", ""])
    else:
        lines.append("No completed figure is claimed.")
    if canonical.get("task_responses"):
        lines.extend(["", "## Task-bound responses", ""])
        for rid, response in canonical["task_responses"].items():
            lines.extend([f"### {rid}", "", fmt(response.get("value")), "",
                          f"Evidence analyses: {response.get('analysis_ids', [])}; source references: {response.get('source_refs', [])}", ""])
    lines.extend(["", "## Uncertainty, failures and reproduction", ""])
    for item in canonical.get("uncertainty", []):
        lines.append(f"- {item.get('stage', 'general')}: {item.get('message', item)}")
    for error in canonical.get("errors", []):
        lines.append(f"- {error.get('stage', error.get('analysis_id', 'error'))} [{error.get('category', 'unknown')}]: {error.get('message', error)}")
    lines.extend(["", f"Code SHA-256: `{canonical['run']['code_sha256']}`. The manifest binds stage inputs, outputs and dependencies; `result.json`, this report, analysis tables and figure captions are projected from the same canonical result.", ""])
    return "\n".join(lines)


def render_html(markdown):
    body = "<pre style='white-space:pre-wrap;font-family:sans-serif'>" + (
        markdown.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")) + "</pre>"
    return "<!doctype html><meta charset='utf-8'><title>Analysis report</title>" + body


def refresh_html_export(output, canonical, force=False):
    # HTML is an optional export, but when present it must match the current Markdown status and numbers.
    html_name = canonical.get("artifacts", {}).get("html")
    if not html_name and force and (output / "report.html").is_file():
        html_name = "report.html"
    if html_name:
        markdown = (output / "report.md").read_text(encoding="utf-8")
        atomic_write(output / html_name, render_html(markdown))


def run_report(ctx, output, case, task_text):
    # Core report was already saved after every earlier stage; this stage adds editable/optional exports.
    exports = {}
    issues = []
    formats = ctx["plan"].get("report", {}).get("formats", ["html"])
    if set(formats) & {"html", "docx", "pptx"}:
        try:
            if os.environ.get("SCI_FAIL_OPTIONAL") == "html":
                raise StageError("tool_failure", "Injected optional HTML export failure")
            markdown = (output / "report.md").read_text(encoding="utf-8")
            atomic_write(output / "report.html", render_html(markdown))
            exports["html"] = "report.html"
        except StageError as exc:
            issues.append(exc.as_dict("report"))
    if set(formats) & {"docx", "pptx"}:
        # Editable Office output is optional and must be accompanied by real rendering.
        office = shutil.which("libreoffice")
        if not office:
            issues.append({"stage": "report", "category": "tool_failure", "message": "LibreOffice unavailable; requested Office export not fabricated"})
        else:
            try:
                if os.environ.get("SCI_FAIL_OPTIONAL") == "office":
                    raise StageError("tool_failure", "Injected optional Office export failure")
                for fmt_name in set(formats) & {"docx", "pptx"}:
                    filter_spec = {"docx": "docx:Office Open XML Text",
                                   "pptx": "pptx:Impress MS PowerPoint 2007 XML"}[fmt_name]
                    subprocess.run([office, "--headless", "--convert-to", filter_spec, "--outdir", str(output), str(output / "report.html")],
                                   check=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    target = output / f"report.{fmt_name}"
                    if not target.is_file() or target.stat().st_size == 0:
                        raise StageError("tool_failure", f"Office converter did not create {target.name}")
                    subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", str(output), str(target)],
                                   check=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    pdf = output / "report.pdf"
                    if not pdf.is_file() or pdf.stat().st_size == 0:
                        raise StageError("tool_failure", "Office preview PDF was not rendered")
                    subprocess.run(["pdftoppm", "-f", "1", "-singlefile", "-png", str(pdf), str(output / "report-preview")],
                                   check=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    exports[fmt_name] = target.name
                    exports["office_preview_pdf"] = "report.pdf"
                    exports["office_preview_png"] = "report-preview.png"
            except (StageError, subprocess.SubprocessError, OSError) as exc:
                issues.append(exc.as_dict("report") if isinstance(exc, StageError) else
                              {"stage": "report", "category": "tool_failure", "message": str(exc)})
    dump_json(ctx["stage_dir"] / "exports.json", {"exports": exports, "issues": issues})
    return {"exports": exports, "export_issues": issues, "artifacts": {"exports": "exports.json"}}


def artifact_hashes(stage_dir, result):
    paths = set()
    for value in result.get("artifacts", {}).values():
        path = stage_dir / value
        if path.is_file():
            paths.add(path)
    return {str(p.relative_to(stage_dir)): sha256_file(p) for p in sorted(paths)}


def stage_fingerprint(stage, basis, dependencies):
    return canonical_hash({"stage": stage, "basis": basis, "dependencies": dependencies})


def verify_stage(manifest, stage, fingerprint, dependency_hashes):
    entry = manifest["stages"].get(stage)
    if not entry or entry.get("status") != "complete" or entry.get("fingerprint") != fingerprint:
        return False, "missing, incomplete, or fingerprint changed"
    if entry.get("revision") != manifest.get("revision"):
        return False, "revision changed"
    if entry.get("dependencies") != dependency_hashes:
        return False, "dependency versions changed"
    stage_dir = Path(manifest["work_root"]) / "stages" / stage
    for rel, expected in entry.get("output_hashes", {}).items():
        path = stage_dir / rel
        if not path.is_file() or sha256_file(path) != expected:
            return False, f"cache hash mismatch: {rel}"
    return True, "valid"


def load_stage_result(manifest, stage):
    return read_json(Path(manifest["work_root"]) / "stages" / stage / "stage-result.json")


def copy_stage_outputs(stage, result, ctx, output):
    if stage == "clean":
        records = read_jsonl(ctx["stage_paths"]["clean"] / "cleaned.jsonl")
        schema_columns = set()
        for mapping in ctx["import_result"]["field_mapping"].values():
            schema_columns.update(mapping)
        value_columns = {c for r in records for c in r["values"]}
        columns = ["record_id", "included", "source_refs", "exclusion_reasons", "flags"] + sorted(schema_columns | value_columns)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", dir=output, delete=False) as handle:
            temp = Path(handle.name)
            writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            for rec in records:
                writer.writerow({"record_id": rec["record_id"], "included": rec["included"],
                                 "source_refs": json.dumps(rec["source_refs"], ensure_ascii=False),
                                 "exclusion_reasons": ";".join(rec.get("exclusion_reasons", [])),
                                 "flags": ";".join(rec.get("flags", [])), **rec["values"]})
        os.replace(temp, output / "cleaned.csv")
        ledger = read_jsonl(ctx["stage_paths"]["clean"] / "ledger.jsonl")
        fields = ["rule_id", "action", "record_id", "source_refs", "column", "before", "after", "reason"]
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", dir=output, delete=False) as handle:
            temp = Path(handle.name)
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            for row in ledger:
                writer.writerow(dict(row, source_refs=json.dumps(row["source_refs"], ensure_ascii=False)))
        os.replace(temp, output / "cleaning-ledger.csv")
    if stage == "analyze":
        rows = analysis_csv_rows(result["analyses"])
        fields = sorted({k for row in rows for k in row}) if rows else ["analysis_id"]
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", dir=output, delete=False) as handle:
            temp = Path(handle.name)
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temp, output / "analysis-results.csv")
        dump_json(output / "analysis-results.json", result["analyses"])


def compose_canonical(ctx, status=None):
    manifest, plan = ctx["manifest"], ctx["plan"]
    canonical = initial_canonical(manifest["case_id"], manifest["code_sha256"], manifest["run_id"], manifest["revision"])
    discovery = read_json(Path(manifest["work_root"]) / "discovery.json")
    canonical["data_profile"] = discovery["profiles"]
    canonical["source_status"] = discovery.get("source_status", {})
    canonical["errors"].extend(discovery.get("errors", []))
    canonical["task_responses"] = {}
    for response in plan.get("task_responses", []):
        canonical["task_responses"][response["response_id"]] = {
            "value": response.get("value"), "analysis_ids": response.get("analysis_ids", []),
            "source_refs": response.get("source_refs", []), "uncertainty": response.get("uncertainty", [])}
    for stage in STAGES:
        entry = manifest["stages"].get(stage, {})
        if entry.get("status") != "complete" or entry.get("revision") != manifest["revision"]:
            # Never compose a later-stage artifact from an older run after a gap/failure.
            break
        result = load_stage_result(manifest, stage)
        if stage == "import":
            canonical["sources"] = result["sources"]
            canonical["queries"] = result["queries"]
            canonical["field_mapping"] = result["field_mapping"]
            canonical["joins"] = result["joins"]
        elif stage == "clean":
            canonical["cleaning"] = result["summary"]
            canonical["change_records"] = result["summary"]["change_records"]
            canonical["artifacts"].update({"cleaned_table": "cleaned.csv", "cleaning_ledger": "cleaning-ledger.csv"})
        elif stage == "analyze":
            canonical["analyses"] = result["analyses"]
            canonical["errors"].extend(result.get("analysis_issues", []))
            canonical["artifacts"].update({"analysis_table": "analysis-results.csv", "analysis_json": "analysis-results.json"})
        elif stage == "visualize":
            canonical["figures"] = result["figures"]
            canonical["errors"].extend(result.get("figure_issues", []))
        elif stage == "report":
            canonical["artifacts"].update(result.get("exports", {}))
            canonical["errors"].extend(result.get("export_issues", []))
    # Resolve task response paths only after all current upstream results are composed.
    for response in plan.get("task_responses", []):
        if "value_path" in response:
            try:
                canonical["task_responses"][response["response_id"]]["value"] = get_path(canonical, response["value_path"])
            except StageError as exc:
                canonical["task_responses"][response["response_id"]]["value"] = None
                canonical["errors"].append(exc.as_dict("report"))
    canonical["uncertainty"] = []
    for analysis in canonical["analyses"].values():
        for note in analysis.get("uncertainty", []):
            canonical["uncertainty"].append({"stage": "analyze", "analysis_id": analysis["analysis_id"], "message": note})
    for error in canonical["errors"]:
        canonical["uncertainty"].append({"stage": error.get("stage", "analyze"), "message": error.get("message", "")})
    if status:
        canonical["status"] = status
    elif any(e.get("status") == "failed" for e in manifest["stages"].values()):
        canonical["status"] = "partial" if canonical["sources"] else "failed"
    elif all(manifest["stages"].get(s, {}).get("status") == "complete" and
             manifest["stages"][s].get("revision") == manifest["revision"] for s in STAGES):
        canonical["status"] = "partial" if canonical["errors"] else "success"
    else:
        canonical["status"] = "in_progress"
    return canonical


def publish(ctx, canonical, case, task_text):
    output = Path(ctx["manifest"]["output_root"])
    spec = contract_spec(case)
    result, unresolved = project_result(canonical, spec, ctx["plan"].get("output_mapping", {}))
    final = canonical["status"] in {"success", "partial"}
    type_problems = validate_result_types(result, spec, final=final)
    canonical["quality"] = {"contract_valid": not unresolved and not type_problems,
                            "unresolved_contract_fields": unresolved, "contract_problems": type_problems,
                            "all_source_hashes_current": all(
                                source.get("sha256") == ctx["manifest"]["input_hashes"].get(source.get("path"), {}).get("sha256")
                                for source in canonical.get("sources", {}).values()),
                            "final_semantic_audit": "pending" if canonical["status"] == "success" else "not_applicable"}
    if type_problems or unresolved and canonical["status"] == "success":
        canonical["status"] = "partial"
        canonical["errors"].append({"stage": "report", "category": "task_contract_failure",
                                    "message": "Closed contract has unresolved or type-invalid fields",
                                    "details": {"unresolved": unresolved, "problems": type_problems}})
    result, _ = project_result(canonical, spec, ctx["plan"].get("output_mapping", {}))
    dump_json(output / "result.json", result)
    dump_json(Path(ctx["manifest"]["work_root"]) / "canonical-result.json", canonical)
    atomic_write(output / "report.md", render_report(canonical, case, task_text))
    dump_json(output / "provenance.json", {"run": canonical["run"], "sources": canonical["sources"],
                                            "input_hashes": ctx["manifest"]["input_hashes"],
                                            "stage_status": {k: v.get("status") for k, v in ctx["manifest"]["stages"].items()}})


def run_pipeline(args):
    deadline = time.monotonic() + args.deadline_seconds if args.deadline_seconds else None
    discovery = discover(args, preserve_manifest=True)
    input_root, work, output = Path(args.input).resolve(), Path(args.work).resolve(), Path(args.output).resolve()
    plan = read_json(args.plan)
    case = read_json(input_root / "case.json")
    task_text = load_task(input_root)
    validate_plan(plan, case, discovery["input_hashes"])
    manifest_path = work / "run-manifest.json"
    manifest = read_json(manifest_path)
    plan_hash = canonical_hash(plan)
    basis = canonical_hash({"inputs": discovery["input_hashes"], "plan_sha256": plan_hash,
                            "code_sha256": discovery["code_sha256"], "schema_version": SCHEMA_VERSION})
    if manifest.get("basis") != basis:
        manifest["revision"] = int(manifest.get("revision", 0)) + 1
        manifest["history"].append({"event": "basis_changed", "at": now(), "revision": manifest["revision"],
                                    "previous_basis": manifest.get("basis"), "basis": basis})
        manifest["basis"] = basis
    manifest["plan_sha256"] = plan_hash
    manifest["deadline_seconds"] = args.deadline_seconds
    stage_paths = {s: work / "stages" / s for s in STAGES}
    ctx = {"manifest": manifest, "plan": plan, "stage_paths": stage_paths, "deadline": deadline}
    dependency_hashes = {}
    valid_results = {}
    invalidate = args.invalidate
    if invalidate:
        if invalidate not in STAGES:
            raise StageError("task_contract_failure", f"Unknown invalidation stage: {invalidate}")
    invalidating_downstream = False
    final_error = None
    for stage in STAGES:
        if deadline and time.monotonic() > deadline:
            final_error = StageError("time_budget_exhausted", f"Deadline exhausted before {stage}")
            canonical = compose_canonical(ctx)
            canonical["errors"].append(final_error.as_dict(stage))
            canonical["status"] = "partial" if canonical["sources"] else "failed"
            publish(ctx, canonical, case, task_text)
            refresh_html_export(output, canonical, force=True)
            break
        fingerprint = stage_fingerprint(stage, basis, dependency_hashes)
        stage_dir = stage_paths[stage]
        stage_dir.mkdir(parents=True, exist_ok=True)
        valid, reason = verify_stage(manifest, stage, fingerprint, dependency_hashes)
        if invalidate == stage:
            invalidating_downstream = True
        if invalidating_downstream:
            valid, reason = False, "upstream rebuilt, cache invalid, or explicit invalidation"
        if valid:
            result = load_stage_result(manifest, stage)
            valid_results[stage] = result
            dependency_hashes[stage] = {"fingerprint": fingerprint, "outputs": manifest["stages"][stage]["output_hashes"]}
            continue
        entry = dict(manifest["stages"].get(stage, {}))
        entry.update({"stage": stage, "status": "running", "revision": manifest["revision"],
                      "fingerprint": fingerprint, "dependencies": dependency_hashes.copy(),
                      "input_hashes": discovery["input_hashes"], "plan_sha256": plan_hash,
                      "code_sha256": discovery["code_sha256"], "started_at": now(),
                      "attempts": int(entry.get("attempts", 0)) + 1, "invalidation_reason": reason,
                      "ended_at": None, "error": None})
        manifest["stages"][stage] = entry
        dump_json(manifest_path, manifest)
        try:
            if os.environ.get("SCI_FAIL_STAGE") == stage:
                raise StageError("tool_failure", f"Injected hard failure at {stage}")
            stage_ctx = dict(ctx, stage_dir=stage_dir, import_result=valid_results.get("import"),
                             clean_result=valid_results.get("clean"))
            if stage == "import":
                result = run_import(stage_ctx)
            elif stage == "clean":
                result = run_clean(stage_ctx)
            elif stage == "analyze":
                result = run_analyze(stage_ctx)
            elif stage == "visualize":
                result = run_visualize(stage_ctx, output)
            else:
                result = run_report(stage_ctx, output, case, task_text)
            dump_json(stage_dir / "stage-result.json", result)
            outputs = artifact_hashes(stage_dir, result)
            outputs["stage-result.json"] = sha256_file(stage_dir / "stage-result.json")
            entry.update({"status": "complete", "ended_at": now(), "output_hashes": outputs})
            valid_results[stage] = result
            dependency_hashes[stage] = {"fingerprint": fingerprint, "outputs": outputs}
            copy_stage_outputs(stage, result, dict(stage_ctx, stage_paths=stage_paths), output)
            # A rebuilt stage invalidates every downstream stage even if deterministic bytes happen to match.
            invalidating_downstream = True
        except Exception as exc:
            error = exc if isinstance(exc, StageError) else StageError("tool_failure", str(exc), {"traceback": traceback.format_exc(limit=3)})
            entry.update({"status": "failed", "ended_at": now(), "error": error.as_dict(stage)})
            final_error = error
            dump_json(manifest_path, manifest)
            canonical = compose_canonical(ctx)
            canonical["errors"].append(error.as_dict(stage))
            canonical["status"] = "partial" if canonical["sources"] else "failed"
            publish(ctx, canonical, case, task_text)
            refresh_html_export(output, canonical, force=True)
            break
        dump_json(manifest_path, manifest)
        canonical = compose_canonical(ctx)
        publish(ctx, canonical, case, task_text)
    if final_error:
        dump_json(manifest_path, manifest)
        return 2, final_error.as_dict()
    canonical = compose_canonical(ctx)
    publish(ctx, canonical, case, task_text)
    # If editable Office output was requested, refresh it from the status-complete Markdown, then render previews again.
    office_formats = set(plan.get("report", {}).get("formats", [])) & {"docx", "pptx"}
    if office_formats and all(fmt_name in canonical.get("artifacts", {}) for fmt_name in office_formats):
        report_dir = work / "stages" / "report"
        refreshed = run_report(dict(ctx, stage_dir=report_dir), output, case, task_text)
        dump_json(report_dir / "stage-result.json", refreshed)
        report_outputs = artifact_hashes(report_dir, refreshed)
        report_outputs["stage-result.json"] = sha256_file(report_dir / "stage-result.json")
        manifest["stages"]["report"]["output_hashes"] = report_outputs
        dump_json(manifest_path, manifest)
        canonical = compose_canonical(ctx)
        publish(ctx, canonical, case, task_text)
    refresh_html_export(output, canonical)
    audit_result = audit_current(input_root, work, output, plan, case, manifest, canonical)
    dump_json(output / "audit.json", audit_result)
    if not audit_result["valid"]:
        canonical["status"] = "partial"
        canonical["errors"].append({"stage": "report", "category": "semantic_audit_failure",
                                    "message": "Final output audit failed", "details": audit_result["problems"]})
        canonical["quality"]["final_semantic_audit"] = "failed"
        publish(ctx, canonical, case, task_text)
        refresh_html_export(output, canonical)
        return 3, audit_result
    canonical["quality"]["final_semantic_audit"] = "passed"
    dump_json(work / "canonical-result.json", canonical)
    result, _ = project_result(canonical, contract_spec(case), plan.get("output_mapping", {}))
    dump_json(output / "result.json", result)
    atomic_write(output / "report.md", render_report(canonical, case, task_text))
    refresh_html_export(output, canonical)
    shutil.copyfile(manifest_path, output / "run-manifest.json")
    return 0, {"status": canonical["status"], "run_id": manifest["run_id"], "revision": manifest["revision"],
               "audit_valid": True}


def audit_current(input_root, work, output, plan, case, manifest, canonical):
    problems, checks = [], {}
    current_hashes, _ = list_inputs(input_root)
    checks["input_hashes_match"] = current_hashes == manifest.get("input_hashes")
    if not checks["input_hashes_match"]:
        problems.append("Input files/hashes differ from the manifest")
    spec = contract_spec(case)
    try:
        result = read_json(output / "result.json")
        expected, unresolved = project_result(canonical, spec, plan.get("output_mapping", {}))
        checks["closed_keys"] = set(result) == set(spec) | {"case_id"}
        checks["projection_exact"] = result == expected
        contract_problems = validate_result_types(result, spec, final=canonical["status"] in {"success", "partial"})
        checks["required_fields"] = not contract_problems
        checks["contract_problem_details"] = contract_problems
        if unresolved:
            problems.append(f"Unresolved contract fields: {unresolved}")
        for key, ok in (("closed_keys", checks["closed_keys"]), ("projection_exact", checks["projection_exact"]),
                        ("required_fields", checks["required_fields"])):
            if not ok:
                problems.append(key)
    except Exception as exc:
        problems.append(f"result.json unreadable/invalid: {exc}")
    for stage in STAGES:
        entry = manifest["stages"].get(stage, {})
        if entry.get("status") != "complete":
            problems.append(f"Stage not complete: {stage}")
            continue
        for rel, expected_hash in entry.get("output_hashes", {}).items():
            path = work / "stages" / stage / rel
            if not path.is_file() or sha256_file(path) != expected_hash:
                problems.append(f"Stage artifact hash mismatch: {stage}/{rel}")
    for fid, figure in canonical.get("figures", {}).items():
        if figure["status"] != "complete":
            problems.append(f"Figure failed: {fid}")
            continue
        for field in ("png", "svg", "plot_data"):
            path = output / figure[field]
            if not path.is_file() or path.stat().st_size == 0:
                problems.append(f"Missing figure artifact: {fid}/{field}")
        if sha256_file(output / figure["plot_data"]) != figure["plot_data_sha256"]:
            problems.append(f"Plot data hash mismatch: {fid}")
    if (output / "analysis-results.json").is_file() and canonical.get("analyses"):
        checks["analysis_json_exact"] = read_json(output / "analysis-results.json") == canonical["analyses"]
        if not checks["analysis_json_exact"]:
            problems.append("analysis-results.json differs from canonical analyses")
        expected_rows = analysis_csv_rows(canonical["analyses"])
        with open(output / "analysis-results.csv", encoding="utf-8", newline="") as handle:
            actual_rows = list(csv.DictReader(handle))
        checks["analysis_table_rows"] = len(actual_rows) == len(expected_rows)
        if not checks["analysis_table_rows"]:
            problems.append("analysis-results.csv row count differs from canonical analyses")
    expected_report = render_report(canonical, case, load_task(input_root))
    if (output / "report.md").read_text(encoding="utf-8") != expected_report:
        problems.append("report.md is not the deterministic rendering of canonical results")
    if canonical.get("artifacts", {}).get("html"):
        html_path = output / canonical["artifacts"]["html"]
        if not html_path.is_file() or html_path.read_text(encoding="utf-8") != render_html(expected_report):
            problems.append("report.html is not the deterministic rendering of final report.md")
    for fmt_name in ("docx", "pptx"):
        if canonical.get("artifacts", {}).get(fmt_name):
            target = output / canonical["artifacts"][fmt_name]
            if not target.is_file() or target.stat().st_size == 0:
                problems.append(f"Missing requested editable Office output: {fmt_name}")
            for preview_key in ("office_preview_pdf", "office_preview_png"):
                preview = output / canonical["artifacts"].get(preview_key, "")
                if not preview.is_file() or preview.stat().st_size == 0:
                    problems.append(f"Missing actual Office rendering: {preview_key}")
    return {"valid": not problems, "problems": problems, "checks": checks,
            "run_id": manifest["run_id"], "revision": manifest["revision"]}


def audit_command(args):
    work, output, input_root = Path(args.work).resolve(), Path(args.output).resolve(), Path(args.input).resolve()
    manifest = read_json(work / "run-manifest.json")
    plan = read_json(args.plan)
    case = read_json(input_root / "case.json")
    canonical = read_json(work / "canonical-result.json")
    result = audit_current(input_root, work, output, plan, case, manifest, canonical)
    dump_json(output / "audit.json", result)
    return result


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    def common(sp):
        sp.add_argument("--input", default="/input")
        sp.add_argument("--work", default="/app/work")
        sp.add_argument("--output", default="/app/output")
    d = sub.add_parser("discover", help="Read actual case/task, hash inputs, profile sources, initialize result.json")
    common(d)
    for name in ("run", "resume"):
        r = sub.add_parser(name, help="Run all stages with only-if-valid reuse" if name == "run" else "Resume the same chain")
        common(r)
        r.add_argument("--plan", required=True)
        r.add_argument("--invalidate", choices=STAGES)
        r.add_argument("--deadline-seconds", type=float, default=780)
    a = sub.add_parser("audit", help="Independently recheck current hashes, closed projection and artifact consistency")
    common(a)
    a.add_argument("--plan", required=True)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "discover":
            value = discover(args)
            print(json.dumps({"status": "discovered", "case_id": value["case_id"],
                              "contract_fields": list(value["contract_fields"]),
                              "profiled_inputs": list(value["profiles"]),
                              "available_sources": value.get("available_sources", []),
                              "failed_sources": value.get("failed_sources", []),
                              "plan_draft": "plan.draft.json"}, ensure_ascii=False))
            return 0
        if args.command in {"run", "resume"}:
            code, value = run_pipeline(args)
            print(json.dumps(clean_json(value), ensure_ascii=False))
            return code
        value = audit_command(args)
        print(json.dumps(clean_json(value), ensure_ascii=False))
        return 0 if value["valid"] else 3
    except StageError as exc:
        print(json.dumps(exc.as_dict(), ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
