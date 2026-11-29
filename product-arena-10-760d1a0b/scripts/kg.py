#!/usr/bin/env python3
"""Evidence-bound, two-paper literature knowledge-graph compiler.

Standard library is used for parsing, validation, querying and GraphML/SVG export.
Matplotlib is used only for the real PNG preview when it is available.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import re
import sys
import textwrap
import unicodedata
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

VERSION = "1.2.0"
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
TEXT_KEYS = ("text", "paragraph_text", "plain_text", "normalized_text", "content")
PARAGRAPH_ID_KEYS = ("paragraph_id", "jats_paragraph_id", "paragraphId", "jats_id")
EVIDENCE_TYPES = {
    "author_direct": "direct_result",
    "author_methods": "direct_methods",
    "author_interpretation": "author_interpretation",
    "cited_prior_work": "secondary_report",
    "inferred": "inference",
    "unresolved": "unresolved",
}
PREDICATES = {
    "uses", "compares", "outperforms", "supports", "contradicts", "measures",
    "evaluates", "reports", "has_condition", "has_value", "part_of", "causes",
    "increases", "decreases", "associated_with", "synthesized_by",
    "characterized_by", "trained_on", "tested_on", "instance_of", "other",
}
CONDITIONAL_PREDICATES = {
    "compares", "outperforms", "causes", "increases", "decreases", "has_value",
}
PREDICATE_OBJECT_TYPES = {
    "has_condition": {"condition"},
    "has_value": {"measurement", "metric"},
    "characterized_by": {"method"},
    "synthesized_by": {"method", "process"},
    "trained_on": {"dataset"},
    "tested_on": {"dataset", "sample", "task"},
}
PROTECTED_INSTANCE_TYPES = {"sample", "model", "dataset", "condition", "measurement"}
RECOMMENDED_TYPES = {
    "researcher", "paper", "material", "method", "task", "metric", "finding",
    "sample", "model", "dataset", "condition", "measurement", "process",
    "software", "organism", "device", "other",
}


class KGError(Exception):
    pass


def load_json(path: Path):
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise KGError(f"required JSON file not found: {path}")
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise KGError(f"cannot read JSON {path}: {exc}")


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(temporary, path)


def mark_result_partial(result, code, message, manual_handoff=None):
    """Add a failure without assuming that a partially built result is well formed."""
    result["status"] = "partial"
    uncertainties = result.get("uncertainties")
    if not isinstance(uncertainties, list):
        uncertainties = []
        result["uncertainties"] = uncertainties
    item = {"code": code, "description": message}
    if item not in uncertainties:
        uncertainties.append(item)
    validation = result.get("validation")
    if not isinstance(validation, dict):
        validation = {"valid": False, "errors": [], "warnings": []}
        result["validation"] = validation
    errors = validation.get("errors")
    if not isinstance(errors, list):
        errors = []
    errors.append(message)
    validation.update({"valid": False, "errors": errors})
    if not isinstance(validation.get("warnings"), list):
        validation["warnings"] = []
    run_status = result.get("run_status")
    if not isinstance(run_status, dict):
        run_status = {}
    run_status.update({"state": "partial", "reason": message, "errors": errors})
    if manual_handoff:
        run_status["manual_handoff"] = manual_handoff
    result["run_status"] = run_status


def write_result_with_recovery(result, output: Path | None, work: Path | None = None):
    """Write result.json last, or leave an explicitly named partial recovery file.

    The primary write is atomic through write_json.  If its target is blocked, do not
    delete an unknown file/directory; retain other artifacts and try bounded alternatives.
    """
    primary_error = None
    attempts = []
    if output is not None:
        primary = output / "result.json"
        try:
            write_json(primary, result)
            return primary
        except Exception as exc:
            primary_error = exc
            message = f"cannot write {primary}: {type(exc).__name__}: {exc}"
            attempts.append(message)
            mark_result_partial(
                result, "result_write_failed", message,
                "The primary output/result.json could not be replaced. Inspect the named "
                "recovery-result.json and repair output filesystem permissions or path types.",
            )
            attempts_paths = [output / "recovery-result.json"]
            if work is not None:
                attempts_paths.append(work / "recovery-result.json")
    else:
        attempts_paths = [work / "recovery-result.json"] if work is not None else []

    for path in dict.fromkeys(attempts_paths):
        try:
            if isinstance(result.get("run_status"), dict):
                result["run_status"]["recovery_result"] = str(path)
            write_json(path, result)
            return path
        except Exception as exc:
            attempts.append(f"cannot write {path}: {type(exc).__name__}: {exc}")
    detail = "; ".join(attempts) or "no writable result or recovery path was available"
    raise RuntimeError(detail) from primary_error


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def clean_space(value: str) -> str:
    return " ".join(value.split())


def string_value(value) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def list_value(value):
    return value if isinstance(value, list) else []


def normalize_label(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    value = value.replace("–", "-").replace("—", "-").replace("−", "-")
    return clean_space(re.sub(r"[^\w\s+\-°/]", " ", value, flags=re.UNICODE))


def identity_label(value: str) -> str:
    return re.sub(r"[^\w]+", "", normalize_label(value), flags=re.UNICODE)


def find_named(root: Path, name: str) -> Path | None:
    direct = root / name
    if direct.is_file():
        return direct
    if not root.is_dir():
        return None
    matches = sorted(p for p in root.rglob(name) if p.is_file())
    return matches[0] if matches else None


def fallback_source(path: Path) -> str:
    name = path.name.casefold()
    if "primary" in name:
        return "primary"
    if "secondary" in name:
        return "secondary"
    return "material"


def paragraph_records(path: Path):
    """Extract organizer-supplied paragraph IDs without inventing PDF locations."""
    data = load_json(path)
    records = []
    conflicts = []
    metadata = {}

    def walk(node, context):
        if isinstance(node, dict):
            source = context.get("source_id")
            for key in ("source_id", "paper_id", "document_id"):
                candidate = string_value(node.get(key))
                if candidate:
                    source = candidate
                    break
            # A document-level id is accepted only when no paragraph text is present.
            if not any(isinstance(node.get(k), str) for k in TEXT_KEYS):
                candidate = string_value(node.get("id"))
                if candidate and any(k in node for k in ("paragraphs", "body", "sections")):
                    source = candidate
            section = context.get("section")
            for key in ("section", "section_title", "heading"):
                candidate = string_value(node.get(key))
                if candidate:
                    section = candidate
                    break
            locator = context.get("locator")
            for key in ("locator", "jats_path", "figure", "table", "caption_id"):
                candidate = string_value(node.get(key))
                if candidate:
                    locator = candidate
                    break
            pid = None
            for key in PARAGRAPH_ID_KEYS:
                pid = string_value(node.get(key))
                if pid:
                    break
            text = None
            for key in TEXT_KEYS:
                if isinstance(node.get(key), str):
                    text = node[key]
                    break
            if text is not None and not pid:
                pid = string_value(node.get("id"))
            if pid and text is not None:
                records.append({
                    "source_id": source or fallback_source(path),
                    "paragraph_id": pid,
                    "section": section,
                    "locator": locator,
                    "text": text,
                    "sha256": sha256_bytes(text.encode("utf-8")),
                })
            # Some indexes encode paragraphs as {paragraph_id: text}.
            paragraphs = node.get("paragraphs")
            if isinstance(paragraphs, dict):
                for key, value in paragraphs.items():
                    if isinstance(value, str):
                        records.append({
                            "source_id": source or fallback_source(path),
                            "paragraph_id": str(key),
                            "section": section,
                            "locator": locator,
                            "text": value,
                            "sha256": sha256_bytes(value.encode("utf-8")),
                        })
            child_context = {"source_id": source, "section": section, "locator": locator}
            for key, value in node.items():
                if key in TEXT_KEYS or isinstance(value, (str, int, float, bool, type(None))):
                    continue
                walk(value, child_context)
        elif isinstance(node, list):
            for value in node:
                walk(value, context)

    if isinstance(data, dict):
        for key in ("source_id", "doi", "title", "authors", "license"):
            if key in data:
                metadata[key] = copy.deepcopy(data[key])
    walk(data, {"source_id": metadata.get("source_id") or fallback_source(path)})

    unique = []
    seen = {}
    for record in records:
        key = (record["source_id"], record["paragraph_id"])
        normalized = clean_space(record["text"])
        if key in seen:
            previous = seen[key]
            if clean_space(previous["text"]) != normalized:
                conflicts.append({
                    "kind": "duplicate_paragraph_id_with_different_text",
                    "source_id": key[0], "paragraph_id": key[1],
                    "kept_file": previous["origin"], "other_file": str(path),
                })
            continue
        record["origin"] = path.name
        seen[key] = record
        unique.append(record)
    return unique, metadata, conflicts


def manifest_records(data):
    records = []
    if not isinstance(data, (dict, list)):
        return records

    def walk(node):
        if isinstance(node, dict):
            if any(k in node for k in ("doi", "title", "authors", "source_id")):
                records.append(node)
            for value in node.values():
                if isinstance(value, (dict, list)):
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(data)
    return records


def load_materials(input_dir: Path):
    primary_path = find_named(input_dir, "primary-material.json")
    secondary_path = find_named(input_dir, "secondary-material.json")
    aggregate_path = find_named(input_dir, "material.json")
    if not (primary_path or secondary_path or aggregate_path):
        raise KGError("no primary-material.json, secondary-material.json or material.json found")

    case_path = find_named(input_dir, "case.json")
    case = load_json(case_path) if case_path else {}
    manifest_path = find_named(input_dir, "corpus-manifest.json")
    manifest = load_json(manifest_path) if manifest_path else {}
    records = manifest_records(manifest)

    def matching_record(source_id=None, role=None):
        if source_id is not None:
            for record in records:
                if not isinstance(record, dict):
                    continue
                if source_id in [string_value(record.get(k)) for k in ("source_id", "paper_id", "document_id", "id")]:
                    return record
        if role is not None:
            for record in records:
                if isinstance(record, dict) and string_value(record.get("role")) == role:
                    return record
        return None

    paragraphs = []
    metadata_by_role = {}
    conflicts = []
    used_paths = []
    # Read every available JSON representation. Individual papers have priority on conflicts;
    # aggregate material can supply a missing paper or missing paragraphs.
    for role, path in (("primary", primary_path), ("secondary", secondary_path)):
        if path:
            rows, meta, issues = paragraph_records(path)
            paragraphs.extend(rows)
            metadata_by_role[role] = meta
            conflicts.extend(issues)
            used_paths.append(path)
    if aggregate_path:
        rows, meta, issues = paragraph_records(aggregate_path)
        paragraphs.extend(rows)
        metadata_by_role["material"] = meta
        conflicts.extend(issues)
        used_paths.append(aggregate_path)
    if not paragraphs:
        raise KGError(
            "material JSON contains no paragraphs with organizer paragraph_id and text; "
            "publisher XML is retained for markup cross-checking but cannot substitute for organizer IDs"
        )

    # Multiple formats of one paper are deduplicated, not counted as independent evidence.
    unique = []
    seen = {}
    for row in paragraphs:
        key = (row["source_id"], row["paragraph_id"])
        if key in seen:
            if clean_space(seen[key]["text"]) != clean_space(row["text"]):
                conflicts.append({
                    "kind": "source_paragraph_text_conflict", "source_id": key[0],
                    "paragraph_id": key[1], "kept_origin": seen[key]["origin"],
                    "other_origin": row["origin"],
                })
            continue
        seen[key] = row
        unique.append(row)
    paragraphs = unique
    source_order = []
    for row in paragraphs:
        if row["source_id"] not in source_order:
            source_order.append(row["source_id"])

    primary_ids = []
    secondary_ids = []
    for row in paragraphs:
        origin = row.get("origin", "")
        target = primary_ids if origin == "primary-material.json" else secondary_ids if origin == "secondary-material.json" else None
        if target is not None and row["source_id"] not in target:
            target.append(row["source_id"])

    # Metadata-only individual files and aggregate-only inputs use explicit source/manifest
    # roles where available; otherwise the aggregate's document order decides primary/secondary.
    for role, target in (("primary", primary_ids), ("secondary", secondary_ids)):
        if target:
            continue
        hints = [metadata_by_role.get(role, {}).get("source_id")]
        record = matching_record(role=role) or {}
        hints.extend(record.get(k) for k in ("source_id", "paper_id", "document_id", "id"))
        for hint in hints:
            hint = string_value(hint)
            if hint in source_order and hint not in primary_ids and hint not in secondary_ids:
                target.append(hint)
                break
    if not primary_ids and source_order:
        first = source_order[0]
        if first not in secondary_ids:
            primary_ids = [first]
    if not secondary_ids:
        remaining = [s for s in source_order if s not in primary_ids]
        if len(remaining) == 1:
            secondary_ids = remaining
    if len(source_order) != 2 or len(primary_ids) != 1 or len(secondary_ids) != 1 or set(primary_ids) & set(secondary_ids):
        raise KGError(
            "exactly two independent papers with distinct, unambiguous source_id values are required; "
            "multiple formats of one paper do not satisfy this requirement"
        )

    sources = []
    for role, ids in (("primary", primary_ids), ("secondary", secondary_ids)):
        for index, source_id in enumerate(ids):
            record = matching_record(source_id=source_id, role=role) or {}
            local_meta = metadata_by_role.get(role, {})
            # Root case metadata belongs only to the first paper by contract.
            root_meta = case if role == "primary" and index == 0 else {}
            sources.append({
                "source_id": source_id,
                "role": role,
                "doi": record.get("doi") or local_meta.get("doi") or root_meta.get("doi"),
                "title": record.get("title") or local_meta.get("title") or root_meta.get("title"),
                "authors": record.get("authors") or local_meta.get("authors") or root_meta.get("authors"),
                "license": record.get("license") or local_meta.get("license") or record.get("licence"),
                "source_hash": record.get("sha256") or record.get("source_hash") or record.get("hash"),
                "paragraph_count": sum(r["source_id"] == source_id for r in paragraphs),
            })

    input_files = []
    for path in sorted(set(used_paths + ([manifest_path] if manifest_path else []))):
        input_files.append({"file": path.name, "sha256": sha256_file(path)})
    for name in ("primary-publisher.xml", "secondary-publisher.xml"):
        path = find_named(input_dir, name)
        if path:
            input_files.append({"file": path.name, "sha256": sha256_file(path), "role": "formula_and_markup_crosscheck_only"})
    return {
        "paragraphs": paragraphs,
        "sources": sources,
        "primary_source_ids": primary_ids,
        "secondary_source_ids": secondary_ids,
        "input_conflicts": conflicts,
        "input_files": input_files,
        "case": case,
        "case_path": str(case_path) if case_path else None,
        "task_path": str(find_named(input_dir, "task.md") or ""),
    }


def contract_info(case):
    contract = case.get("output_contract", {}) if isinstance(case, dict) else {}
    if not isinstance(contract, dict):
        contract = {}
    # Accept an optional filename wrapper without recursively flattening nested schemas.
    schema = contract.get("result.json") if isinstance(contract.get("result.json"), dict) else contract
    specs = {}
    required = []
    properties = schema.get("properties")
    if isinstance(properties, dict):
        for key, value in properties.items():
            specs[key] = value if isinstance(value, dict) else {}
    if isinstance(schema.get("required"), list):
        required.extend(x for x in schema["required"] if isinstance(x, str))
    fields = schema.get("fields")
    if isinstance(fields, dict):
        for key, value in fields.items():
            specs.setdefault(key, value if isinstance(value, dict) else {})
    elif isinstance(fields, list):
        for item in fields:
            if isinstance(item, str):
                specs.setdefault(item, {})
            elif isinstance(item, dict) and string_value(item.get("name")):
                specs.setdefault(item["name"], item)
    # Plain top-level field maps are accepted; nested property names remain nested.
    if not any(k in schema for k in ("properties", "fields", "required", "$schema")):
        controls = {"type", "description", "items", "additionalProperties", "title"}
        if schema and not set(schema).issubset(controls):
            for key, value in schema.items():
                if isinstance(value, (dict, str)):
                    specs.setdefault(key, value if isinstance(value, dict) else {})
    for key in specs:
        if isinstance(specs[key], dict) and specs[key].get("required") is True:
            required.append(key)
    if "case_id" in specs:
        required.append("case_id")
    return {"raw": contract, "fields": sorted(set(specs) | set(required)), "specs": specs, "required": sorted(set(required))}


def case_identifier(case):
    if not isinstance(case, dict):
        return "unknown-case"
    for key in ("case_id", "caseId", "id"):
        value = string_value(case.get(key))
        if value:
            return value
    return "unknown-case"


def empty_result(index, contract):
    result = {
        "case_id": contract.get("case_id", "unknown-case"),
        "status": "partial",
        "run_status": {"state": "partial", "reason": "initialized before semantic extraction"},
        "sources": list_value(index.get("sources")),
        "input_files": list_value(index.get("input_files")),
        "entities": [], "relations": [], "graph": {"nodes": [], "edges": []},
        "alignment_decisions": [], "queries": [],
        "uncertainties": [{"code": "not_run", "description": "semantic draft has not been compiled"}],
        "conflicts": list_value(index.get("input_conflicts")), "change_records": [], "artifacts": [],
        "validation": {"valid": False, "errors": ["semantic draft has not been compiled"], "warnings": []},
    }
    for field in list_value(contract.get("fields")):
        if isinstance(field, str):
            result.setdefault(field, None)
    return result


def blank_contract():
    return {"case_id": "unknown-case", **contract_info({})}


def blank_index():
    return {"sources": [], "input_conflicts": [], "input_files": []}


def command_init(args):
    input_dir = Path(args.input).resolve()
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    case = {}
    contract = blank_contract()
    index = blank_index()
    stage = "case"
    try:
        case_path = find_named(input_dir, "case.json")
        case = load_json(case_path) if case_path else {}
        contract = {"case_id": case_identifier(case), **contract_info(case)}
        stage = "materials"
        index = load_materials(input_dir)
        # Establish the formal partial before any secondary work-file or preview I/O.
        # Later failures must never leave an earlier success looking current.
        stage = "early_result"
        write_json(output / "result.json", empty_result(index, contract))
    except Exception as exc:
        # Do not mislabel an output failure after successful parsing as bad material.
        if stage != "early_result":
            index = blank_index()
        write_json(work / "contract.json", contract)
        result = empty_result(index, contract)
        code = {
            "case": "invalid_or_unreadable_case",
            "materials": "missing_or_unreadable_material",
            "early_result": "early_partial_write_failed",
        }[stage]
        message = str(exc) if isinstance(exc, KGError) else f"unexpected {type(exc).__name__}: {exc}"
        handoff = {
            "case": "Repair case.json and rerun init.",
            "materials": "Supply two parseable paper files with distinct source_id values, then rerun init.",
            "early_result": "Repair the output result.json path or filesystem; parsed source metadata is retained in this partial recovery.",
        }[stage]
        result["uncertainties"] = [{"code": code, "description": message}]
        result["validation"] = {"valid": False, "errors": [message], "warnings": []}
        result["run_status"] = {"state": "partial", "reason": message, "manual_handoff": handoff}
        write_result_with_recovery(result, output, work)
        if isinstance(exc, KGError):
            raise
        raise KGError(f"{stage} initialization failed: {message}") from exc
    # Do not duplicate full case content into the work index.
    case = index.pop("case")
    case_path = index.pop("case_path")
    task_path = index.pop("task_path")
    write_json(work / "index.json", index)
    write_json(work / "contract.json", contract)
    if task_path:
        (work / "task-path.txt").write_text(task_path + "\n", encoding="utf-8")
    used_paragraph_names = set()
    for source in index["sources"]:
        source_id = source["source_id"]
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", source_id)
        needs_hash = len(safe) > 64 or not safe
        safe = safe[:64] if safe else "source"
        stem = f"paragraphs-{safe}"
        if needs_hash or f"{stem}.txt" in used_paragraph_names:
            stem += "-" + sha256_bytes(source_id.encode("utf-8"))[:10]
        serial = 2
        base_stem = stem
        while f"{stem}.txt" in used_paragraph_names:
            stem = f"{base_stem}-{serial}"
            serial += 1
        paragraph_name = f"{stem}.txt"
        used_paragraph_names.add(paragraph_name)
        lines = []
        for row in index["paragraphs"]:
            if row["source_id"] != source_id:
                continue
            section = row["section"] or "section not reported"
            locator = row["locator"] or "JATS paragraph"
            lines.append(f"[{source_id} | {row['paragraph_id']} | {section} | {locator}]\n{row['text']}\n")
        (work / paragraph_name).write_text("\n".join(lines), encoding="utf-8")
    template = {
        "entities": [], "relations": [], "alignment_decisions": [], "queries": [],
        "uncertainties": [], "conflicts": [], "result_fields": {},
    }
    write_json(work / "draft-template.json", template)
    print(json.dumps({
        "status": "initialized", "case_id": case_identifier(case),
        "sources": index["sources"],
        "paragraphs": len(index["paragraphs"]),
        "contract_fields": contract["fields"],
        "work": str(work), "output": str(output),
        "next": "Read task.md and paragraphs-*.txt; write draft.json, then run build.",
    }, ensure_ascii=False, indent=2))


def load_work(work: Path):
    index = load_json(work / "index.json")
    contract = load_json(work / "contract.json")
    return index, contract


def command_show(args):
    index, _ = load_work(Path(args.work).resolve())
    rows = index["paragraphs"]
    if args.source:
        rows = [r for r in rows if r["source_id"] == args.source]
    if args.paragraph:
        wanted = set(args.paragraph)
        rows = [r for r in rows if r["paragraph_id"] in wanted]
    rows = rows[args.start:args.start + args.limit]
    for row in rows:
        print(f"[{row['source_id']} | {row['paragraph_id']} | {row.get('section') or 'section not reported'}]")
        print(row["text"])
        print()
    print(json.dumps({"returned": len(rows), "start": args.start, "limit": args.limit}, ensure_ascii=False))


def evidence_items(value):
    if isinstance(value, dict):
        return [value]
    return value if isinstance(value, list) else []


def validate_evidence(value, paragraph_map, errors, path):
    items = evidence_items(value)
    if not items:
        errors.append(f"{path}: at least one evidence object is required")
        return []
    validated = []
    for i, item in enumerate(items):
        where = f"{path}[{i}]"
        if not isinstance(item, dict):
            errors.append(f"{where}: evidence must be an object")
            continue
        source = string_value(item.get("source_id"))
        pid = string_value(item.get("paragraph_id"))
        quote = item.get("quote")
        kind = string_value(item.get("evidence_type"))
        if not source or not pid:
            errors.append(f"{where}: source_id and paragraph_id are required")
            continue
        row = paragraph_map.get((source, pid))
        if row is None:
            errors.append(f"{where}: source_id/paragraph_id not present in the corresponding paper index")
            continue
        if not isinstance(quote, str) or not clean_space(quote):
            errors.append(f"{where}: quote must be a non-empty original string")
            continue
        if len(quote) > 600:
            errors.append(f"{where}: quote exceeds 600 characters; use the shortest sufficient contiguous excerpt")
        if quote not in row["text"]:
            errors.append(f"{where}: quote is not an exact contiguous substring (including whitespace) of {source}/{pid}")
        if kind not in EVIDENCE_TYPES:
            errors.append(f"{where}: evidence_type must be one of {sorted(EVIDENCE_TYPES)}")
        for forbidden in ("page", "pdf_page", "pdfPage"):
            if item.get(forbidden) is not None:
                errors.append(f"{where}: PDF page fields are unavailable in this input; use the JATS paragraph ID")
        validated.append({
            "source_id": source, "paragraph_id": pid, "quote": quote,
            "section": row.get("section"), "locator": row.get("locator"),
            "evidence_type": kind, "evidence_strength": EVIDENCE_TYPES.get(kind, "unresolved"),
        })
    return validated


def valid_id(value):
    return bool(isinstance(value, str) and ID_RE.fullmatch(value))


def acronym(label):
    compact = re.sub(r"[^A-Za-z0-9]", "", label)
    return compact.casefold() if 2 <= len(compact) <= 12 and " " not in label.strip() else None


def initials(label):
    ignored = {"of", "and", "the", "for", "with", "by"}
    words = [w for w in re.split(r"[\s\-/]+", normalize_label(label)) if w and w not in ignored]
    return "".join(w[0] for w in words if w and w[0].isascii())


def alignment_candidates(entities, primary_ids, secondary_ids):
    candidates = []
    primary = [e for e in entities if e.get("source_id") in primary_ids]
    secondary = [e for e in entities if e.get("source_id") in secondary_ids]
    for left, right in itertools.product(primary, secondary):
        left_names = [left["label"]] + list_value(left.get("aliases"))
        right_names = [right["label"]] + list_value(right.get("aliases"))
        reasons = set()
        for a, b in itertools.product(left_names, right_names):
            if not isinstance(a, str) or not isinstance(b, str):
                continue
            if identity_label(a) and identity_label(a) == identity_label(b):
                reasons.add("normalized_label_match")
            acr_a, acr_b = acronym(a), acronym(b)
            if acr_a and len(b.split()) > 1 and acr_a == initials(b):
                reasons.add("abbreviation_full_name_match")
            if acr_b and len(a.split()) > 1 and acr_b == initials(a):
                reasons.add("abbreviation_full_name_match")
        if (left.get("scope") == "instance" and right.get("scope") == "instance"
                and left.get("entity_type") == right.get("entity_type")
                and left.get("entity_type") in PROTECTED_INSTANCE_TYPES):
            reasons.add("protected_instance_same_type_requires_identity_review")
        if not reasons:
            continue
        ids = sorted([left["entity_id"], right["entity_id"]])
        digest = hashlib.sha1("|".join(ids).encode("utf-8")).hexdigest()[:10]
        risk = "instance_identity_conflict" if left.get("scope") == "instance" or right.get("scope") == "instance" else "concept_candidate"
        candidates.append({
            "candidate_id": f"C-{digest}", "entity_ids": ids,
            "match_basis": sorted(reasons), "risk": risk,
            "required_action": "keep_separate or unresolved for instances; merge only supported shared concepts",
        })
    return candidates


def validate_entities(draft, index):
    errors, warnings = [], []
    paragraph_map = {(r["source_id"], r["paragraph_id"]): r for r in index["paragraphs"]}
    source_ids = {s["source_id"] for s in index["sources"]}
    entities = []
    seen = set()
    for i, raw in enumerate(list_value(draft.get("entities"))):
        path = f"entities[{i}]"
        if not isinstance(raw, dict):
            errors.append(f"{path}: must be an object")
            continue
        entity = copy.deepcopy(raw)
        eid = entity.get("entity_id")
        if not valid_id(eid):
            errors.append(f"{path}.entity_id: required stable ID matching {ID_RE.pattern}")
            continue
        if eid in seen:
            errors.append(f"{path}.entity_id: duplicate {eid}")
            continue
        seen.add(eid)
        source = string_value(entity.get("source_id"))
        label = string_value(entity.get("label"))
        etype = string_value(entity.get("entity_type"))
        scope = string_value(entity.get("scope"))
        if source not in source_ids:
            errors.append(f"{path}.source_id: unknown or missing {source!r}")
        if not label:
            errors.append(f"{path}.label: exact surface mention is required")
            continue
        if not etype:
            errors.append(f"{path}.entity_type: required")
        elif etype not in RECOMMENDED_TYPES:
            warnings.append(f"{path}.entity_type: non-standard type {etype!r}; define it in result_fields if used")
        if scope not in ("concept", "instance"):
            errors.append(f"{path}.scope: must be concept or instance")
        if scope == "instance" and not string_value(entity.get("instance_identity")):
            errors.append(f"{path}.instance_identity: required; names alone do not identify samples/models/datasets/conditions")
        if "attributes" in entity and not isinstance(entity["attributes"], dict):
            errors.append(f"{path}.attributes: must be a JSON object with source-supported values")
        aliases = entity.get("aliases", [])
        if not isinstance(aliases, list):
            errors.append(f"{path}.aliases: must be a list of source-supported strings")
            aliases = []
        entity["aliases"] = aliases
        evidence = validate_evidence(entity.get("evidence"), paragraph_map, errors, path + ".evidence")
        if evidence and source and any(e["source_id"] != source for e in evidence):
            errors.append(f"{path}.evidence: entity source_id must match all of its evidence")
        if label and evidence and not any(label in e["quote"] for e in evidence):
            errors.append(f"{path}.label: exact mention {label!r} is not contained in its evidence quote")
        for alias in aliases:
            if not string_value(alias):
                errors.append(f"{path}.aliases: every alias must be a non-empty string")
            elif evidence and not any(alias in e["quote"] for e in evidence):
                errors.append(f"{path}.aliases: alias {alias!r} must occur exactly in the entity's evidence or dedicated alias evidence")
        entity["normalized_label"] = string_value(entity.get("normalized_label")) or normalize_label(label)
        entity["evidence"] = evidence
        entities.append(entity)
    if not entities:
        errors.append("entities: at least one source-bound entity is required")
    return entities, errors, warnings


def validate_relations(draft, entities, index):
    errors, warnings = [], []
    paragraph_map = {(r["source_id"], r["paragraph_id"]): r for r in index["paragraphs"]}
    entity_map = {e["entity_id"]: e for e in entities}
    source_ids = {s["source_id"] for s in index["sources"]}
    relations = []
    seen = set()
    for i, raw in enumerate(list_value(draft.get("relations"))):
        path = f"relations[{i}]"
        if not isinstance(raw, dict):
            errors.append(f"{path}: must be an object")
            continue
        relation = copy.deepcopy(raw)
        for required_key in ("relation_id", "source_id", "subject_id", "predicate", "object_id", "claim_origin", "polarity", "conditions", "evidence"):
            if required_key not in relation:
                errors.append(f"{path}.{required_key}: required field is missing")
        rid = relation.get("relation_id")
        if not valid_id(rid):
            errors.append(f"{path}.relation_id: required stable ID")
            continue
        if rid in seen:
            errors.append(f"{path}.relation_id: duplicate {rid}")
            continue
        seen.add(rid)
        subject, obj = relation.get("subject_id"), relation.get("object_id")
        endpoints_valid = (valid_id(subject) and valid_id(obj) and subject in entity_map and obj in entity_map)
        if not endpoints_valid:
            errors.append(f"{path}: subject_id and object_id must reference declared entities")
        predicate = string_value(relation.get("predicate"))
        if predicate not in PREDICATES:
            errors.append(f"{path}.predicate: unsupported {predicate!r}; choose a defined directed predicate")
        source = string_value(relation.get("source_id"))
        if source not in source_ids:
            errors.append(f"{path}.source_id: unknown or missing {source!r}")
        origin = string_value(relation.get("claim_origin"))
        if origin not in ("current_authors", "cited_prior_work", "synthesis"):
            errors.append(f"{path}.claim_origin: current_authors, cited_prior_work or synthesis is required")
        polarity = string_value(relation.get("polarity"))
        if polarity not in ("asserted", "negated", "uncertain"):
            errors.append(f"{path}.polarity: asserted, negated or uncertain is required")
        evidence = validate_evidence(relation.get("evidence"), paragraph_map, errors, path + ".evidence")
        if evidence and source and not relation.get("cross_paper_synthesis"):
            if any(e["source_id"] != source for e in evidence):
                errors.append(f"{path}.evidence: all evidence must belong to relation source_id unless cross_paper_synthesis is true")
        allowed_evidence = {
            "current_authors": {"author_direct", "author_methods", "author_interpretation"},
            "cited_prior_work": {"cited_prior_work"},
            "synthesis": {"inferred"},
        }
        if origin in allowed_evidence and evidence and any(e["evidence_type"] not in allowed_evidence[origin] for e in evidence):
            errors.append(f"{path}: claim_origin={origin} is incompatible with the supplied evidence_type")
        cross_synthesis = relation.get("cross_paper_synthesis", False)
        if not isinstance(cross_synthesis, bool):
            errors.append(f"{path}.cross_paper_synthesis: must be boolean when supplied")
            cross_synthesis = False
        relation["cross_paper_synthesis"] = cross_synthesis
        if origin == "synthesis" and not cross_synthesis:
            errors.append(f"{path}: claim_origin=synthesis requires cross_paper_synthesis=true and evidence from both papers")
        if endpoints_valid and predicate in PREDICATE_OBJECT_TYPES:
            actual_type = entity_map[obj].get("entity_type")
            if actual_type not in PREDICATE_OBJECT_TYPES[predicate]:
                errors.append(f"{path}: {predicate} requires object type {sorted(PREDICATE_OBJECT_TYPES[predicate])}, got {actual_type!r}; check direction and entity typing")
        if endpoints_valid and evidence:
            endpoint_sources = {entity_map[subject].get("source_id"), entity_map[obj].get("source_id")}
            evidence_sources = {e["source_id"] for e in evidence}
            if not relation.get("cross_paper_synthesis"):
                if len(endpoint_sources) > 1:
                    errors.append(f"{path}: cross-paper endpoints require an explicitly labelled synthesis, not co-occurrence")
                if endpoint_sources != {source}:
                    errors.append(f"{path}: ordinary relation endpoints must both belong to relation source_id {source!r}; do not attach another paper's samples or values")
            if relation.get("cross_paper_synthesis"):
                all_sources = set(index["primary_source_ids"]) | set(index["secondary_source_ids"])
                if origin != "synthesis" or len(endpoint_sources) < 2 or not all_sources.issubset(evidence_sources):
                    errors.append(f"{path}: cross-paper synthesis requires claim_origin=synthesis, endpoints spanning both papers, and inferred evidence from both papers")
                if any(e["evidence_type"] != "inferred" for e in evidence):
                    errors.append(f"{path}: cross-paper synthesis evidence_type must be inferred")
        conditions = relation.get("conditions")
        condition_status = string_value(relation.get("condition_status"))
        if predicate in CONDITIONAL_PREDICATES:
            if not isinstance(conditions, list):
                errors.append(f"{path}.conditions: list required for directional/quantified claims")
                conditions = []
            if condition_status not in ("reported", "not_reported", "not_applicable"):
                errors.append(f"{path}.condition_status: reported, not_reported or not_applicable is required")
            if conditions and condition_status != "reported":
                errors.append(f"{path}.condition_status: must be reported when conditions are listed")
            if not conditions and condition_status == "reported":
                errors.append(f"{path}.conditions: non-empty when condition_status=reported")
        if conditions is None:
            conditions = []
        if not isinstance(conditions, list) or any(not isinstance(c, str) for c in conditions):
            errors.append(f"{path}.conditions: must be a list of source-supported strings")
            conditions = []
        for condition in conditions:
            if evidence and not any(condition in e["quote"] for e in evidence):
                errors.append(f"{path}.conditions: condition {condition!r} must occur in this relation's own evidence, not another sample/figure")
        condition_entities = relation.get("condition_entity_ids", [])
        if not isinstance(condition_entities, list) or any(not valid_id(c) or c not in entity_map for c in condition_entities):
            errors.append(f"{path}.condition_entity_ids: must reference declared condition entities")
            condition_entities = []
        for condition_id in condition_entities:
            condition_entity = entity_map[condition_id]
            if condition_entity.get("entity_type") != "condition":
                errors.append(f"{path}.condition_entity_ids: {condition_id} is not typed as condition")
            if condition_entity.get("source_id") != source and not relation.get("cross_paper_synthesis"):
                errors.append(f"{path}.condition_entity_ids: cannot attach {condition_id} from another paper to a source-scoped relation")
        relation["evidence"] = evidence
        relation["conditions"] = conditions
        relation["condition_entity_ids"] = condition_entities
        if endpoints_valid:
            relations.append(relation)
    if not list_value(draft.get("relations")):
        errors.append("relations: at least one evidence-bound directed relation is required")
    return relations, errors, warnings


def union_groups(entities, decisions):
    parent = {e["entity_id"]: e["entity_id"] for e in entities}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for decision in decisions:
        if decision["action"] in ("merge_concept", "merge_alias"):
            ids = decision["entity_ids"]
            for other in ids[1:]:
                union(ids[0], other)
    groups = {}
    for e in entities:
        groups.setdefault(find(e["entity_id"]), []).append(e)
    return groups, find


def validate_alignments(draft, entities, index):
    errors, warnings = [], []
    paragraph_map = {(r["source_id"], r["paragraph_id"]): r for r in index["paragraphs"]}
    entity_map = {e["entity_id"]: e for e in entities}
    candidates = alignment_candidates(entities, index["primary_source_ids"], index["secondary_source_ids"])
    candidate_map = {c["candidate_id"]: c for c in candidates}
    decisions = []
    seen = set()
    coverage_counts = {}
    pair_actions = {}
    for i, raw in enumerate(list_value(draft.get("alignment_decisions"))):
        path = f"alignment_decisions[{i}]"
        if not isinstance(raw, dict):
            errors.append(f"{path}: must be an object")
            continue
        decision = copy.deepcopy(raw)
        did = decision.get("decision_id")
        if not valid_id(did):
            errors.append(f"{path}.decision_id: required stable ID")
            continue
        if did in seen:
            errors.append(f"{path}.decision_id: duplicate {did}")
            continue
        seen.add(did)
        ids = decision.get("entity_ids")
        if not isinstance(ids, list) or len(ids) < 2 or any(not valid_id(x) or x not in entity_map for x in ids):
            errors.append(f"{path}.entity_ids: at least two declared entities are required")
            continue
        if len(set(ids)) != len(ids):
            errors.append(f"{path}.entity_ids: duplicates are not allowed")
        action = string_value(decision.get("action"))
        if action not in ("merge_concept", "merge_alias", "keep_separate", "unresolved"):
            errors.append(f"{path}.action: unsupported {action!r}")
            continue
        cid = string_value(decision.get("candidate_id"))
        if cid:
            if cid not in candidate_map:
                errors.append(f"{path}.candidate_id: not a generated cross-paper candidate")
            else:
                coverage_counts[cid] = coverage_counts.get(cid, 0) + 1
                if set(ids) != set(candidate_map[cid]["entity_ids"]):
                    errors.append(f"{path}: entity_ids must match generated candidate {cid}")
        rationale = string_value(decision.get("rationale"))
        if not rationale or len(rationale) < 20:
            errors.append(f"{path}.rationale: provide specific terminological or identity evidence, not a generic label-match statement")
        sources = {entity_map[x]["source_id"] for x in ids}
        scopes = {entity_map[x].get("scope") for x in ids}
        types = {entity_map[x].get("entity_type") for x in ids}
        if action == "merge_concept":
            if len(sources) < 2:
                errors.append(f"{path}: merge_concept is for cross-paper shared concepts; use merge_alias within one paper")
            if scopes != {"concept"}:
                errors.append(f"{path}: physical samples, model instances, datasets, conditions or measurements cannot be merged across papers by name")
            if len(types) > 1:
                errors.append(f"{path}: cannot merge different entity types")
        if action == "merge_alias":
            if len(sources) != 1:
                errors.append(f"{path}: merge_alias is within one paper; use merge_concept for cross-paper concepts")
            if len(types) != 1 or len(scopes) != 1:
                errors.append(f"{path}: merge_alias requires identical entity_type and scope")
            if "instance" in scopes:
                identities = {clean_space(entity_map[x].get("instance_identity", "")).casefold() for x in ids}
                if len(identities) != 1:
                    errors.append(f"{path}: instances with different identity descriptions cannot be alias-merged")
        canonical = decision.get("canonical_id")
        if action in ("merge_concept", "merge_alias"):
            if canonical not in ids:
                errors.append(f"{path}.canonical_id: must be one of the merged member IDs")
            elif action == "merge_concept" and entity_map[canonical]["source_id"] not in index["primary_source_ids"]:
                errors.append(f"{path}.canonical_id: an existing primary-paper ID must be retained on secondary insertion")
        evidence = validate_evidence(decision.get("evidence"), paragraph_map, errors, path + ".evidence") if decision.get("evidence") is not None else []
        if not evidence:
            # Member evidence is the deterministic default; decisions still carry inspectable quotes.
            for eid in ids:
                evidence.extend(copy.deepcopy(entity_map[eid]["evidence"]))
        if len(sources) > 1 and not sources.issubset({e["source_id"] for e in evidence}):
            errors.append(f"{path}.evidence: cross-paper decision needs evidence from every involved source")
        for left, right in itertools.combinations(sorted(ids), 2):
            pair_actions.setdefault((left, right), set()).add(action)
        decision["evidence"] = evidence
        decisions.append(decision)
    for candidate in candidates:
        candidate_id = candidate["candidate_id"]
        count = coverage_counts.get(candidate_id, 0)
        if count == 0:
            errors.append(f"alignment candidate {candidate_id} ({', '.join(candidate['entity_ids'])}) lacks a merge/keep_separate/unresolved decision")
        elif count != 1:
            errors.append(f"alignment candidate {candidate_id} must be covered exactly once; found {count} decisions")
    for pair, actions in pair_actions.items():
        if any(a.startswith("merge_") for a in actions) and ({"keep_separate", "unresolved"} & actions):
            errors.append(f"alignment decisions conflict for pair {pair}: {sorted(actions)}")
    groups, find = union_groups(entities, [d for d in decisions if d["action"] in ("merge_concept", "merge_alias")])
    for members in groups.values():
        group_types = {e.get("entity_type") for e in members}
        group_scopes = {e.get("scope") for e in members}
        group_sources = {e.get("source_id") for e in members}
        if len(group_types) != 1 or len(group_scopes) != 1:
            errors.append(f"merge group {[e['entity_id'] for e in members]} mixes entity types or scopes")
        if len(group_sources) > 1 and group_scopes != {"concept"}:
            errors.append(f"merge group {[e['entity_id'] for e in members]} illegally combines cross-paper instances")
    for decision in decisions:
        ids = decision["entity_ids"]
        if decision["action"] in ("keep_separate", "unresolved"):
            for left, right in itertools.combinations(ids, 2):
                if find(left) == find(right):
                    errors.append(f"{decision['decision_id']}: {left} and {right} are merged elsewhere despite {decision['action']}")
    # A group may not carry two different requested canonical IDs.
    requested = {}
    for decision in decisions:
        if decision["action"] in ("merge_concept", "merge_alias"):
            root = find(decision["entity_ids"][0])
            canonical = decision.get("canonical_id")
            if requested.setdefault(root, canonical) != canonical:
                errors.append(f"merge group containing {decision['entity_ids'][0]} has conflicting canonical IDs")
    if not decisions and candidates:
        errors.append("alignment_decisions: generated cross-paper candidates must all be reviewed")
    return decisions, candidates, groups, find, errors, warnings


def canonical_graph(entities, relations, decisions, groups, find, index):
    entity_map = {e["entity_id"]: e for e in entities}
    canonical_choice = {}
    canonical_label = {}
    for decision in decisions:
        if decision["action"] in ("merge_concept", "merge_alias"):
            root = find(decision["entity_ids"][0])
            canonical_choice[root] = decision.get("canonical_id")
            if string_value(decision.get("canonical_label")):
                canonical_label[root] = decision["canonical_label"].strip()
    nodes = []
    id_map = {}
    primary = set(index["primary_source_ids"])
    for root, members in groups.items():
        member_ids = [e["entity_id"] for e in members]
        primary_members = [e for e in members if e["source_id"] in primary]
        default = (primary_members or members)[0]["entity_id"]
        canonical = canonical_choice.get(root) or default
        if canonical not in member_ids:
            canonical = default
        for eid in member_ids:
            id_map[eid] = canonical
        representative = entity_map[canonical]
        is_merged_concept = len(members) > 1 and all(e.get("scope") == "concept" for e in members)
        aliases = []
        for member in members:
            for value in [member["label"]] + list_value(member.get("aliases")):
                if isinstance(value, str) and value not in aliases:
                    aliases.append(value)
        evidence = []
        seen_evidence = set()
        for member in members:
            for item in member["evidence"]:
                key = (item["source_id"], item["paragraph_id"], clean_space(item["quote"]), item["evidence_type"])
                if key not in seen_evidence:
                    seen_evidence.add(key)
                    evidence.append(copy.deepcopy(item))
        source_order = {s["source_id"]: i for i, s in enumerate(index["sources"])}
        node = {
            "entity_id": canonical,
            "label": canonical_label.get(root) or representative["label"],
            "normalized_label": representative.get("normalized_label") or normalize_label(representative["label"]),
            "entity_type": representative.get("entity_type"),
            "scope": representative.get("scope"),
            "aliases": aliases,
            "source_ids": sorted({e["source_id"] for e in members}, key=lambda s: source_order.get(s, 999)),
            "member_entity_ids": member_ids,
            "evidence": evidence,
        }
        if not is_merged_concept:
            # Never pool instance attributes or values across papers.
            for key in ("instance_identity", "attributes"):
                if key in representative:
                    node[key] = copy.deepcopy(representative[key])
        nodes.append(node)
    nodes.sort(key=lambda n: n["entity_id"])
    edges = []
    for relation in relations:
        if relation.get("subject_id") not in id_map or relation.get("object_id") not in id_map:
            continue
        edge = copy.deepcopy(relation)
        edge["subject_mention_id"] = relation["subject_id"]
        edge["object_mention_id"] = relation["object_id"]
        edge["subject_id"] = id_map[relation["subject_id"]]
        edge["object_id"] = id_map[relation["object_id"]]
        edge["condition_entity_ids"] = [id_map[x] for x in relation.get("condition_entity_ids", [])]
        edges.append(edge)
    edges.sort(key=lambda e: e["relation_id"])
    return {
        "schema_version": "evidence-literature-kg/v1",
        "location_type": "organizer-supplied JATS paragraph_id; not PDF pages",
        "source_ids": [s["source_id"] for s in index["sources"]],
        "nodes": nodes, "edges": edges,
    }, id_map


def evidence_for_subgraph(nodes, edges):
    result = []
    seen = set()
    for item in list(nodes) + list(edges):
        for evidence in item.get("evidence", []):
            key = (evidence["source_id"], evidence["paragraph_id"], clean_space(evidence["quote"]), evidence["evidence_type"])
            if key not in seen:
                seen.add(key)
                result.append(copy.deepcopy(evidence))
    return result


def execute_query(spec, graph, id_map):
    if not isinstance(spec, dict):
        raise KGError("query spec must be an object")
    op = spec.get("op")
    nodes = {n["entity_id"]: n for n in graph["nodes"]}
    edges = graph["edges"]
    selected_edges = []
    selected_nodes = set()
    paths = []

    def canonical(value):
        return id_map.get(value, value)

    def directed_ok(edge, current, direction):
        if direction == "out":
            return edge["subject_id"] == current, edge["object_id"]
        if direction == "in":
            return edge["object_id"] == current, edge["subject_id"]
        if direction == "both":
            if edge["subject_id"] == current:
                return True, edge["object_id"]
            if edge["object_id"] == current:
                return True, edge["subject_id"]
        return False, None

    if op == "neighbors":
        start = canonical(spec.get("entity_id"))
        direction = spec.get("direction")
        if start not in nodes or direction not in ("out", "in", "both"):
            raise KGError("neighbors requires a declared entity_id and direction out/in/both")
        depth = spec.get("max_depth", 1)
        if not isinstance(depth, int) or isinstance(depth, bool) or not 1 <= depth <= 3:
            raise KGError("neighbors max_depth must be an integer from 1 to 3")
        predicates = set(spec.get("predicates") or [])
        frontier = {start}
        visited = {start}
        selected_nodes.add(start)
        for _ in range(depth):
            following = set()
            for edge in edges:
                if predicates and edge["predicate"] not in predicates:
                    continue
                for current in frontier:
                    ok, other = directed_ok(edge, current, direction)
                    if ok:
                        selected_edges.append(edge)
                        selected_nodes.update([edge["subject_id"], edge["object_id"]])
                        if other not in visited:
                            following.add(other)
                            visited.add(other)
            frontier = following
            if not frontier:
                break
    elif op == "path":
        start, target = canonical(spec.get("source_entity_id")), canonical(spec.get("target_entity_id"))
        direction = spec.get("direction")
        if start not in nodes or target not in nodes or direction not in ("out", "in", "both"):
            raise KGError("path requires declared source_entity_id/target_entity_id and direction out/in/both")
        if start == target:
            raise KGError("path requires distinct source and target entities; a zero-edge self-path is not a research result")
        depth = spec.get("max_depth", 4)
        if not isinstance(depth, int) or isinstance(depth, bool) or not 1 <= depth <= 5:
            raise KGError("path max_depth must be an integer from 1 to 5")
        queue = [(start, [start], [])]
        seen_depth = {start: 0}
        while queue and len(paths) < 10:
            current, node_path, edge_path = queue.pop(0)
            if current == target:
                paths.append({"node_ids": node_path, "relation_ids": [e["relation_id"] for e in edge_path]})
                selected_nodes.update(node_path)
                selected_edges.extend(edge_path)
                continue
            if len(edge_path) >= depth:
                continue
            for edge in edges:
                ok, other = directed_ok(edge, current, direction)
                if not ok:
                    continue
                next_depth = len(edge_path) + 1
                if other in node_path or seen_depth.get(other, 99) < next_depth:
                    continue
                seen_depth[other] = next_depth
                queue.append((other, node_path + [other], edge_path + [edge]))
    elif op == "relations":
        direction = spec.get("direction")
        if direction not in ("out", "in", "both"):
            raise KGError("relations requires direction out/in/both")
        entity = canonical(spec.get("entity_id")) if spec.get("entity_id") else None
        if entity and entity not in nodes:
            raise KGError("relations entity_id is not declared")
        predicates = set(spec.get("predicates") or [])
        for edge in edges:
            if predicates and edge["predicate"] not in predicates:
                continue
            if entity:
                ok = ((direction in ("out", "both") and edge["subject_id"] == entity) or
                      (direction in ("in", "both") and edge["object_id"] == entity))
                if not ok:
                    continue
            if spec.get("source_id") and edge.get("source_id") != spec["source_id"]:
                continue
            selected_edges.append(edge)
            selected_nodes.update([edge["subject_id"], edge["object_id"]])
    elif op == "evidence":
        source, pid = spec.get("source_id"), spec.get("paragraph_id")
        if not source or not pid:
            raise KGError("evidence query requires source_id and paragraph_id")
        for node in graph["nodes"]:
            if any(e["source_id"] == source and e["paragraph_id"] == pid for e in node["evidence"]):
                selected_nodes.add(node["entity_id"])
        for edge in edges:
            if any(e["source_id"] == source and e["paragraph_id"] == pid for e in edge["evidence"]):
                selected_edges.append(edge)
                selected_nodes.update([edge["subject_id"], edge["object_id"]])
    else:
        raise KGError("op must be neighbors, path, relations or evidence")

    unique_edges = {e["relation_id"]: e for e in selected_edges}
    result_nodes = [copy.deepcopy(nodes[eid]) for eid in sorted(selected_nodes)]
    result_edges = [copy.deepcopy(unique_edges[eid]) for eid in sorted(unique_edges)]
    if op == "neighbors":
        matched = bool(result_edges)
    elif op == "path":
        matched = bool(paths)
    else:
        matched = bool(result_nodes or result_edges)
    return {
        "matched": matched,
        "nodes": result_nodes, "edges": result_edges, "paths": paths,
        "evidence": evidence_for_subgraph(result_nodes, result_edges),
        "uncertainty": None if matched else "No supported graph relation matched; this is not evidence of absence in the full papers.",
    }


def execute_queries(draft, graph, id_map):
    errors = []
    results = []
    seen = set()
    for i, raw in enumerate(list_value(draft.get("queries"))):
        path = f"queries[{i}]"
        if not isinstance(raw, dict):
            errors.append(f"{path}: must be an object")
            continue
        qid = raw.get("query_id")
        if not valid_id(qid) or qid in seen:
            errors.append(f"{path}.query_id: unique stable ID required")
            continue
        seen.add(qid)
        question = string_value(raw.get("question"))
        if not question:
            errors.append(f"{path}.question: a real research question is required")
        result = {
            "query_id": qid, "question": question,
            "spec": copy.deepcopy(raw.get("spec")), "execution": "executed_by_kg.py",
        }
        try:
            result.update(execute_query(raw.get("spec"), graph, id_map))
        except (KGError, TypeError, AttributeError) as exc:
            errors.append(f"{path}.spec: {exc}")
            result.update({"matched": False, "nodes": [], "edges": [], "paths": [], "evidence": [], "uncertainty": str(exc)})
        results.append(result)
    directed = [r for r in results if isinstance(r.get("spec"), dict) and r["spec"].get("op") in ("neighbors", "path", "relations") and r["spec"].get("direction") in ("out", "in", "both")]
    if len(results) < 3 or len(directed) < 3:
        errors.append("queries: at least three actual directed queries (neighbors/path/relations with explicit direction) are required")
    if directed and not any(r.get("matched") for r in directed):
        errors.append("queries: at least one directed query must return a supported subgraph; three vacuous no-result queries do not demonstrate queryability")
    return results, errors


def validate_auxiliary_lists(draft, index):
    errors = []
    paragraph_map = {(r["source_id"], r["paragraph_id"]): r for r in index["paragraphs"]}
    uncertainties = []
    for i, raw in enumerate(list_value(draft.get("uncertainties"))):
        if not isinstance(raw, dict) or not string_value(raw.get("description")):
            errors.append(f"uncertainties[{i}]: object with description required")
            continue
        item = copy.deepcopy(raw)
        item.setdefault("code", "other")
        if item.get("evidence") is not None:
            item["evidence"] = validate_evidence(item["evidence"], paragraph_map, errors, f"uncertainties[{i}].evidence")
        uncertainties.append(item)
    conflicts = copy.deepcopy(index["input_conflicts"])
    for i, raw in enumerate(list_value(draft.get("conflicts"))):
        if not isinstance(raw, dict) or not string_value(raw.get("description")):
            errors.append(f"conflicts[{i}]: object with description required")
            continue
        item = copy.deepcopy(raw)
        item.setdefault("kind", "source_conflict")
        item.setdefault("resolution", "preserved_unresolved")
        item["evidence"] = validate_evidence(item.get("evidence"), paragraph_map, errors, f"conflicts[{i}].evidence")
        conflicts.append(item)
    return uncertainties, conflicts, errors


def change_records(graph, entities, relations, id_map, decisions, index):
    primary = set(index["primary_source_ids"])
    secondary = set(index["secondary_source_ids"])
    preserved_nodes = sorted({id_map[e["entity_id"]] for e in entities if e["source_id"] in primary})
    preserved_set = set(preserved_nodes)
    added_nodes = sorted(n["entity_id"] for n in graph["nodes"] if n["entity_id"] not in preserved_set)
    merged = []
    for entity in entities:
        if entity["source_id"] in secondary and id_map[entity["entity_id"]] != entity["entity_id"]:
            merged.append({"secondary_entity_id": entity["entity_id"], "retained_primary_entity_id": id_map[entity["entity_id"]]})
    preserved_edges = sorted(r["relation_id"] for r in relations if r.get("source_id") in primary)
    preserved_edge_set = set(preserved_edges)
    return [{
        "operation": "add_secondary_paper",
        "primary_source_ids": sorted(primary), "secondary_source_ids": sorted(secondary),
        "preserved_node_ids": preserved_nodes, "added_node_ids": added_nodes,
        "merged_entity_ids": merged,
        "preserved_relation_ids": preserved_edges,
        "added_relation_ids": sorted(r["relation_id"] for r in relations if r["relation_id"] not in preserved_edge_set),
        "keep_separate_decision_ids": sorted(d["decision_id"] for d in decisions if d["action"] == "keep_separate"),
        "unresolved_decision_ids": sorted(d["decision_id"] for d in decisions if d["action"] == "unresolved"),
        "policy": "Retain primary IDs; merge only supported concepts; preserve source-scoped instances, conditions, values and conflicts.",
    }]


def graphml_export(graph, path):
    ET.register_namespace("", "http://graphml.graphdrawing.org/xmlns")
    ns = "http://graphml.graphdrawing.org/xmlns"
    root = ET.Element(f"{{{ns}}}graphml")
    keys = {}
    definitions = [
        ("node", "label", "string"), ("node", "entity_type", "string"),
        ("node", "scope", "string"), ("node", "source_ids", "string"),
        ("node", "aliases", "string"), ("node", "evidence_json", "string"),
        ("edge", "predicate", "string"), ("edge", "claim_origin", "string"),
        ("edge", "polarity", "string"), ("edge", "conditions", "string"),
        ("edge", "evidence_json", "string"),
    ]
    for domain, name, kind in definitions:
        key = f"{domain[0]}_{name}"
        keys[(domain, name)] = key
        ET.SubElement(root, f"{{{ns}}}key", {"id": key, "for": domain, "attr.name": name, "attr.type": kind})
    container = ET.SubElement(root, f"{{{ns}}}graph", {"id": "literature-kg", "edgedefault": "directed"})
    for item in graph["nodes"]:
        node = ET.SubElement(container, f"{{{ns}}}node", {"id": item["entity_id"]})
        values = {
            "label": item["label"], "entity_type": item.get("entity_type"),
            "scope": item.get("scope"), "source_ids": json.dumps(item["source_ids"], ensure_ascii=False),
            "aliases": json.dumps(item["aliases"], ensure_ascii=False),
            "evidence_json": json.dumps(item["evidence"], ensure_ascii=False),
        }
        for name, value in values.items():
            data = ET.SubElement(node, f"{{{ns}}}data", {"key": keys[("node", name)]})
            data.text = "" if value is None else str(value)
    for item in graph["edges"]:
        edge = ET.SubElement(container, f"{{{ns}}}edge", {
            "id": item["relation_id"], "source": item["subject_id"], "target": item["object_id"],
        })
        values = {
            "predicate": item.get("predicate"), "claim_origin": item.get("claim_origin"),
            "polarity": item.get("polarity"), "conditions": json.dumps(item.get("conditions", []), ensure_ascii=False),
            "evidence_json": json.dumps(item["evidence"], ensure_ascii=False),
        }
        for name, value in values.items():
            data = ET.SubElement(edge, f"{{{ns}}}data", {"key": keys[("edge", name)]})
            data.text = "" if value is None else str(value)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def jsonld_export(graph, path):
    rows = []
    for node in graph["nodes"]:
        rows.append({
            "@id": f"urn:kg:{node['entity_id']}", "@type": "Entity",
            "label": node["label"], "entityType": node["entity_type"], "scope": node["scope"],
            "aliases": node["aliases"], "sourceIds": node["source_ids"], "evidence": node["evidence"],
        })
    for edge in graph["edges"]:
        rows.append({
            "@id": f"urn:kg:{edge['relation_id']}", "@type": "DirectedRelation",
            "subject": {"@id": f"urn:kg:{edge['subject_id']}"},
            "predicate": edge["predicate"], "object": {"@id": f"urn:kg:{edge['object_id']}"},
            "sourceId": edge.get("source_id"), "claimOrigin": edge.get("claim_origin"),
            "polarity": edge.get("polarity"), "conditions": edge.get("conditions", []),
            "evidence": edge["evidence"],
        })
    write_json(path, {"@context": {"@base": "urn:kg:"}, "@graph": rows})


def graph_layout(graph):
    count = len(graph["nodes"])
    width, height = 1400, 1000
    if count == 0:
        return width, height, {}
    cx, cy = width / 2, height / 2 + 25
    radius = min(width, height) * 0.36
    positions = {}
    for i, node in enumerate(graph["nodes"]):
        angle = -math.pi / 2 + 2 * math.pi * i / count
        positions[node["entity_id"]] = (cx + radius * math.cos(angle), cy + radius * math.sin(angle))
    return width, height, positions


def node_color(node, primary_ids):
    sources = set(node.get("source_ids", []))
    if len(sources) > 1:
        return "#2a9d8f"
    if sources & set(primary_ids):
        return "#457b9d"
    return "#e9a23b"


def svg_export(graph, index, path):
    width, height, positions = graph_layout(graph)
    primary = index["primary_source_ids"]
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<defs><marker id="arrow" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z" fill="#59636e"/></marker></defs>',
        '<rect width="100%" height="100%" fill="white"/>',
        '<text x="30" y="38" font-family="sans-serif" font-size="22" font-weight="bold">Evidence-bound literature graph</text>',
        '<text x="30" y="62" font-family="sans-serif" font-size="13" fill="#555">Generated graph preview; not a source-paper figure. Arrows follow predicate direction.</text>',
    ]
    for edge in graph["edges"]:
        if edge["subject_id"] not in positions or edge["object_id"] not in positions:
            continue
        x1, y1 = positions[edge["subject_id"]]
        x2, y2 = positions[edge["object_id"]]
        lines.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#718096" stroke-width="1.3" marker-end="url(#arrow)"><title>{xml_escape(edge["predicate"])}</title></line>')
    for node in graph["nodes"]:
        x, y = positions[node["entity_id"]]
        color = node_color(node, primary)
        title = xml_escape(node["entity_id"] + " | " + ", ".join(node["source_ids"]))
        lines.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="22" fill="{color}" stroke="#333"><title>{title}</title></circle>')
        wrapped = textwrap.wrap(node["label"], width=22)[:3] or [node["entity_id"]]
        start_y = y + 34
        for j, text in enumerate(wrapped):
            lines.append(f'<text x="{x:.1f}" y="{start_y + 15*j:.1f}" text-anchor="middle" font-family="sans-serif" font-size="11">{xml_escape(text)}</text>')
    lines.extend([
        '<text x="30" y="970" font-family="sans-serif" font-size="13" fill="#457b9d">Blue: primary</text>',
        '<text x="150" y="970" font-family="sans-serif" font-size="13" fill="#b47409">Orange: secondary</text>',
        '<text x="310" y="970" font-family="sans-serif" font-size="13" fill="#2a9d8f">Green: explicitly aligned concept</text>',
        '</svg>',
    ])
    path.write_text("\n".join(lines), encoding="utf-8")


def png_export(graph, index, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, FancyArrowPatch

    width, height, positions = graph_layout(graph)
    fig, ax = plt.subplots(figsize=(width / 100, height / 100), dpi=150)
    ax.set_xlim(0, width)
    ax.set_ylim(height, 0)
    ax.axis("off")
    ax.text(30, 38, "Evidence-bound literature graph", fontsize=17, weight="bold", va="center")
    ax.text(30, 65, "Generated preview; not a source-paper figure. Arrows follow predicate direction.", fontsize=9, color="#555555", va="center")
    for edge in graph["edges"]:
        if edge["subject_id"] not in positions or edge["object_id"] not in positions:
            continue
        arrow = FancyArrowPatch(positions[edge["subject_id"]], positions[edge["object_id"]], arrowstyle="-|>", mutation_scale=12, linewidth=0.8, color="#718096", shrinkA=22, shrinkB=22)
        ax.add_patch(arrow)
    for node in graph["nodes"]:
        x, y = positions[node["entity_id"]]
        ax.add_patch(Circle((x, y), 22, facecolor=node_color(node, index["primary_source_ids"]), edgecolor="#333333", linewidth=0.7))
        label = "\n".join(textwrap.wrap(node["label"], width=22)[:3])
        ax.text(x, y + 40, label, ha="center", va="top", fontsize=6.5)
    ax.text(30, 965, "Blue: primary     Orange: secondary     Green: explicitly aligned concept", fontsize=9, color="#444444")
    fig.savefig(path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def markdown_export(graph, path):
    lines = ["# Evidence-bound literature graph", "", "Generated export; locations are organizer JATS paragraph IDs, not PDF pages.", "", "## Directed relations", ""]
    if not graph["edges"]:
        lines.append("No validated directed relations.")
    for edge in graph["edges"]:
        citations = "; ".join(f"{e['source_id']}/{e['paragraph_id']} ({e['evidence_strength']})" for e in edge["evidence"])
        lines.append(f"- `{edge['subject_id']}` — **{edge['predicate']}** → `{edge['object_id']}`; source={edge.get('source_id')}; polarity={edge.get('polarity')}; conditions={json.dumps(edge.get('conditions', []), ensure_ascii=False)}; evidence={citations}.")
    lines.extend(["", "## Canonical entities", ""])
    for node in graph["nodes"]:
        citations = "; ".join(f"{e['source_id']}/{e['paragraph_id']}" for e in node["evidence"])
        lines.append(f"- `{node['entity_id']}`: **{node['label']}** ({node['entity_type']}, {node['scope']}); aliases={json.dumps(node['aliases'], ensure_ascii=False)}; sources={', '.join(node['source_ids'])}; evidence={citations}.")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def export_artifacts(graph, index, output):
    """Export independently so one bad renderer cannot discard the usable graph."""
    artifacts = []
    warnings = []
    export_errors = []

    def remove_if_file(path):
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            pass

    exporters = (
        ("graph.json", lambda path: write_json(path, graph)),
        ("graph.graphml", lambda path: graphml_export(graph, path)),
        ("graph.jsonld", lambda path: jsonld_export(graph, path)),
        ("graph.md", lambda path: markdown_export(graph, path)),
        ("graph.svg", lambda path: svg_export(graph, index, path)),
    )
    for name, exporter in exporters:
        final_path = output / name
        temporary = output / f".{name}.tmp"
        remove_if_file(temporary)
        try:
            exporter(temporary)
            if not temporary.is_file() or temporary.stat().st_size == 0:
                raise RuntimeError("exporter did not create a non-empty file")
            os.replace(temporary, final_path)
        except Exception as exc:
            export_errors.append(f"{name}: export failed ({type(exc).__name__}: {exc}); the stale artifact was removed")
            remove_if_file(temporary)
            remove_if_file(temporary.with_name(temporary.name + ".tmp"))
            remove_if_file(final_path)

    png_path = output / "graph.png"
    temporary_png = output / "graph.tmp.png"
    png_rendered = False
    try:
        png_export(graph, index, temporary_png)
        if not temporary_png.is_file() or temporary_png.stat().st_size == 0:
            raise RuntimeError("renderer did not create a non-empty PNG")
        os.replace(temporary_png, png_path)
        png_rendered = True
    except Exception as exc:
        warnings.append(f"PNG preview could not be rendered ({exc}); SVG remains available")
        remove_if_file(temporary_png)
        remove_if_file(png_path)  # Never expose a stale preview from an earlier graph.
    for name in ("graph.json", "graph.graphml", "graph.jsonld", "graph.md", "graph.svg", "graph.png"):
        path = output / name
        if name == "graph.png" and not png_rendered:
            continue
        if path.is_file():
            artifacts.append({"path": name, "bytes": path.stat().st_size, "sha256": sha256_file(path)})
    return artifacts, warnings, png_rendered, export_errors


def type_matches(value, expected):
    if isinstance(expected, str):
        expected = [expected]
    if not isinstance(expected, list) or not expected:
        return True
    checks = {
        "string": lambda x: isinstance(x, str),
        "array": lambda x: isinstance(x, list),
        "object": lambda x: isinstance(x, dict),
        "number": lambda x: isinstance(x, (int, float)) and not isinstance(x, bool),
        "integer": lambda x: isinstance(x, int) and not isinstance(x, bool),
        "boolean": lambda x: isinstance(x, bool),
        "null": lambda x: x is None,
    }
    return any(isinstance(kind, str) and kind in checks and checks[kind](value) for kind in expected)


def validate_schema_value(value, schema, path, errors):
    """Validate only supported JSON-Schema structure, preserving nested namespaces."""
    if not isinstance(schema, dict):
        return
    if "type" in schema and not type_matches(value, schema.get("type")):
        errors.append(f"{path} has the wrong JSON type; expected {schema.get('type')}")
        return
    if isinstance(schema.get("enum"), list) and value not in schema["enum"]:
        errors.append(f"{path} is not in the contract enum")
    if isinstance(value, dict):
        required = schema.get("required")
        if isinstance(required, list):
            for key in required:
                if isinstance(key, str) and key not in value:
                    errors.append(f"{path}.{key} is required by the nested output contract")
        properties = schema.get("properties")
        if isinstance(properties, dict):
            for key, child_schema in properties.items():
                if key in value:
                    validate_schema_value(value[key], child_schema, f"{path}.{key}", errors)
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            validate_schema_value(item, schema["items"], f"{path}[{index}]", errors)


def validate_projected_evidence(value, index, path, errors, paragraph_map=None):
    """Audit any original-quote objects embedded in custom contract projections."""
    if paragraph_map is None:
        paragraph_map = {(r["source_id"], r["paragraph_id"]): r for r in index["paragraphs"]}
    if isinstance(value, dict):
        if "quote" in value:
            validate_evidence(value, paragraph_map, errors, path)
            return
        for key, item in value.items():
            validate_projected_evidence(item, index, f"{path}.{key}", errors, paragraph_map)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            validate_projected_evidence(item, index, f"{path}[{i}]", errors, paragraph_map)


def resolve_projection(value, context):
    if isinstance(value, dict):
        if set(value) == {"$use"} and isinstance(value["$use"], str):
            current = context
            for part in value["$use"].split("."):
                if not isinstance(current, dict) or part not in current:
                    raise KGError(f"unknown $use path: {value['$use']}")
                current = current[part]
            return copy.deepcopy(current)
        return {key: resolve_projection(item, context) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_projection(item, context) for item in value]
    return value


def project_result(draft, index, contract, graph, decisions, queries, uncertainties, conflicts, changes, artifacts, errors, warnings):
    status = "success" if not errors else "partial"
    context = {
        "case_id": contract["case_id"],
        "status": status, "sources": index["sources"], "input_files": index.get("input_files", []),
        "entities": graph["nodes"], "relations": graph["edges"], "graph": graph,
        "alignment_decisions": decisions, "queries": queries, "query_results": queries,
        "uncertainties": uncertainties, "conflicts": conflicts, "change_records": changes,
        "artifacts": artifacts,
        "validation": {"valid": not errors, "errors": errors, "warnings": warnings},
        "run_status": {"state": status, "errors": errors, "warnings": warnings},
    }
    # The work index deliberately omits case content; contract carries the authoritative ID.
    context["case_id"] = contract["case_id"]
    result_fields = draft.get("result_fields", {})
    if not isinstance(result_fields, dict):
        errors.append("result_fields: must be an object keyed by original output_contract field names")
        result_fields = {}
    try:
        custom = resolve_projection(result_fields, context)
        validate_projected_evidence(custom, index, "result_fields", errors)
    except Exception as exc:
        # A custom output projection must not discard the already validated graph.
        message = (str(exc) if isinstance(exc, KGError) else
                   f"unexpected result projection failure ({type(exc).__name__}: {exc})")
        errors.append(message)
        custom = {}
    result = dict(context)
    result.update(custom)
    result["case_id"] = contract["case_id"]
    result["status"] = "success" if not errors else "partial"
    result["run_status"] = {"state": result["status"], "errors": errors, "warnings": warnings}
    result["validation"] = {"valid": not errors, "errors": errors, "warnings": warnings}
    aliases = {
        "nodes": "entities", "edges": "relations", "knowledge_graph": "graph",
        "alignment": "alignment_decisions", "entity_alignment": "alignment_decisions",
        "source_documents": "sources", "changes": "change_records", "limitations": "uncertainties",
        "graph_file": None, "query_results": "queries",
    }
    for field in contract["fields"]:
        if field in result and result[field] is not None:
            continue
        alias = aliases.get(field)
        if alias and alias in context:
            result[field] = copy.deepcopy(context[alias])
        elif field == "graph_file":
            result[field] = "graph.graphml"
        else:
            result.setdefault(field, None)
            errors.append(f"output_contract field {field!r} is missing; set result_fields[{field!r}] explicitly or use a documented $use projection")
    specs = contract.get("specs", {})
    if not isinstance(specs, dict):
        errors.append("work contract specs must be an object; custom schema checks were not run")
        specs = {}
    for field, spec in specs.items():
        if field in result:
            try:
                validate_schema_value(result[field], spec, f"output_contract field {field!r}", errors)
            except Exception as exc:
                errors.append(
                    f"output_contract field {field!r}: unexpected schema validation failure "
                    f"({type(exc).__name__}: {exc})"
                )
    # Recompute status after projection errors so no invalid result claims success.
    result["status"] = "success" if not errors else "partial"
    result["run_status"] = {"state": result["status"], "errors": errors, "warnings": warnings}
    result["validation"] = {"valid": not errors, "errors": errors, "warnings": warnings}
    return result


def validate_source_coverage(entities, relations, index):
    """A two-paper task must not silently succeed with a one-paper graph."""
    errors = []
    limitations = []
    for source in index["sources"]:
        source_id = source["source_id"]
        missing = []
        if not any(e.get("source_id") == source_id for e in entities):
            message = f"source {source_id!r} has no validated entities in the compiled graph"
            errors.append(message)
            missing.append("entities")
        if not any(r.get("source_id") == source_id for r in relations):
            message = f"source {source_id!r} has no validated directed relations in the compiled graph"
            errors.append(message)
            missing.append("directed relations")
        if missing:
            limitations.append({
                "code": "source_coverage_incomplete",
                "source_id": source_id,
                "description": "Missing validated " + " and ".join(missing) + "; retained available graph artifacts are a partial checkpoint, not a complete two-paper result.",
            })
    return errors, limitations


def build_graph(draft, index, contract, output, work=None):
    errors, warnings = [], []
    if not isinstance(draft, dict):
        raise KGError("draft root must be a JSON object")
    for key in ("entities", "relations", "alignment_decisions", "queries", "uncertainties", "conflicts"):
        if key not in draft:
            errors.append(f"draft.{key}: required array is missing")
        elif not isinstance(draft[key], list):
            errors.append(f"draft.{key}: must be an array")
    entities, issue, warn = validate_entities(draft, index)
    errors.extend(issue); warnings.extend(warn)
    relations, issue, warn = validate_relations(draft, entities, index)
    errors.extend(issue); warnings.extend(warn)
    decisions, candidates, groups, find, issue, warn = validate_alignments(draft, entities, index)
    errors.extend(issue); warnings.extend(warn)
    graph, id_map = canonical_graph(entities, relations, decisions, groups, find, index)
    for relation in graph["edges"]:
        if relation["subject_id"] == relation["object_id"]:
            errors.append(f"{relation['relation_id']}: relation became a self-loop after alignment; review predicate and merge decision")
    queries, issue = execute_queries(draft, graph, id_map)
    errors.extend(issue)
    uncertainties, conflicts, issue = validate_auxiliary_lists(draft, index)
    errors.extend(issue)
    coverage_errors, coverage_limitations = validate_source_coverage(entities, relations, index)
    errors.extend(coverage_errors)
    uncertainties.extend(coverage_limitations)
    for query in queries:
        if query.get("uncertainty") and query.get("execution") == "executed_by_kg.py" and not query.get("matched"):
            uncertainties.append({"code": "query_no_result", "query_id": query["query_id"], "description": query["uncertainty"]})
    changes = change_records(graph, entities, relations, id_map, decisions, index)
    artifacts, render_warnings, png_rendered, export_errors = export_artifacts(graph, index, output)
    errors.extend(export_errors)
    warnings.extend(render_warnings)
    for export_error in export_errors:
        uncertainties.append({"code": "artifact_export_failed", "description": export_error})
    if not png_rendered:
        errors.append("graph.png: a real rendered PNG preview is required alongside the editable SVG/GraphML exports")
        uncertainties.append({"code": "preview_unavailable", "description": "PNG rendering failed; inspect graph.svg and graph.graphml, and install the declared Matplotlib dependency before rerunning."})
    result = project_result(draft, index, contract, graph, decisions, queries, uncertainties, conflicts, changes, artifacts, errors, warnings)
    # Include independently generated candidate coverage as an audit trail.
    result["alignment_audit"] = {
        "generated_candidate_count": len(candidates),
        "covered_candidate_ids": sorted(c["candidate_id"] for c in candidates if any(d.get("candidate_id") == c["candidate_id"] for d in decisions)),
        "candidates": candidates,
    }
    result["validation"]["counts"] = {
        "independent_sources": len(index["sources"]),
        "canonical_nodes": len(graph["nodes"]),
        "directed_edges": len(graph["edges"]),
        "executed_queries": len(queries),
        "matched_queries": sum(bool(q.get("matched")) for q in queries),
        "generated_alignment_candidates": len(candidates),
        "input_conflicts": len(index["input_conflicts"]),
    }
    # Queries are complete before the formal result; result.json is the final checkpoint.
    # Failure of this convenience export must not erase the embedded executed queries/graph.
    queries_path = output / "queries.json"
    try:
        write_json(queries_path, queries)
    except Exception as exc:
        message = (
            f"cannot write {queries_path}: {type(exc).__name__}: {exc}; "
            "the executed queries remain embedded in result.json"
        )
        try:
            if queries_path.is_file():
                queries_path.unlink()
        except OSError:
            pass
        mark_result_partial(
            result, "queries_write_failed", message,
            "Repair the queries.json path or output filesystem and rerun build; "
            "the current partial result.json still contains the graph and executed queries.",
        )
    write_result_with_recovery(result, output, Path(work).resolve() if work is not None else None)
    return result


def command_candidates(args):
    work = Path(args.work).resolve()
    index, _ = load_work(work)
    draft = load_json(Path(args.draft).resolve())
    if not isinstance(draft, dict):
        raise KGError("draft root must be a JSON object")
    entities, errors, _ = validate_entities(draft, index)
    candidates = alignment_candidates(entities, index["primary_source_ids"], index["secondary_source_ids"])
    print(json.dumps({"candidate_count": len(candidates), "candidates": candidates, "entity_errors": errors}, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(2)


def command_build(args):
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    index = blank_index()
    contract = blank_contract()
    stage = "work_contract"
    try:
        loaded_contract = load_json(work / "contract.json")
        if not isinstance(loaded_contract, dict):
            raise KGError("work contract root must be a JSON object")
        contract = {**blank_contract(), **loaded_contract}
        stage = "work_index"
        index = load_json(work / "index.json")
        if not isinstance(index, dict):
            raise KGError("work index root must be a JSON object")
        index = {**blank_index(), **index}
        stage = "draft"
        draft = load_json(Path(args.draft).resolve())
        stage = "build"
        result = build_graph(draft, index, contract, output, work)
    except Exception as exc:
        # A failure must replace stale success output, even when validation itself is malformed.
        if stage == "build" and isinstance(index, dict):
            safe_index = {**blank_index(), **index}
        else:
            safe_index = blank_index()
        if stage != "work_contract" and isinstance(contract, dict):
            safe_contract = {**blank_contract(), **contract}
        else:
            safe_contract = blank_contract()
        result = empty_result(safe_index, safe_contract)
        code = {
            "work_contract": "invalid_or_unreadable_work_contract",
            "work_index": "invalid_or_unreadable_work_index",
            "draft": "invalid_or_unreadable_draft",
            "build": "build_failed",
        }[stage]
        message = str(exc) if isinstance(exc, KGError) else f"unexpected {type(exc).__name__}: {exc}"
        result["uncertainties"] = [{"code": code, "description": message}]
        result["validation"] = {"valid": False, "errors": [message], "warnings": []}
        result["run_status"] = {
            "state": "partial", "reason": message,
            "manual_handoff": "Repair the named work index, contract or draft and rerun build; earlier artifacts may be stale and artifacts=[] in this failure result.",
        }
        write_result_with_recovery(result, output, work)
    print(json.dumps({
        "status": result["status"], "case_id": result["case_id"],
        "nodes": len(result["graph"]["nodes"]), "edges": len(result["graph"]["edges"]),
        "queries": len(result["queries"]), "errors": result["validation"]["errors"],
        "warnings": result["validation"]["warnings"], "output": str(output),
    }, ensure_ascii=False, indent=2))
    if result["validation"]["errors"]:
        raise SystemExit(2)


def make_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="index two papers and write an early partial result")
    init.add_argument("--input", default="/input")
    init.add_argument("--work", default="/app/work")
    init.add_argument("--output", default="/app/output")
    init.set_defaults(func=command_init)
    show = sub.add_parser("show", help="show bounded source paragraphs")
    show.add_argument("--work", default="/app/work")
    show.add_argument("--source")
    show.add_argument("--paragraph", action="append")
    show.add_argument("--start", type=int, default=0)
    show.add_argument("--limit", type=int, default=12)
    show.set_defaults(func=command_show)
    candidates = sub.add_parser("candidates", help="generate independent cross-paper alignment candidates")
    candidates.add_argument("--work", default="/app/work")
    candidates.add_argument("--draft", default="/app/work/draft.json")
    candidates.set_defaults(func=command_candidates)
    build = sub.add_parser("build", help="validate, compile, query and export the graph")
    build.add_argument("--work", default="/app/work")
    build.add_argument("--output", default="/app/output")
    build.add_argument("--draft", default="/app/work/draft.json")
    build.set_defaults(func=command_build)
    return parser


def emergency_context(args):
    """Recover only safe, inspectable metadata; never trust a malformed work root."""
    contract = blank_contract()
    index = blank_index()
    work_value = getattr(args, "work", None)
    if work_value:
        work = Path(work_value).resolve()
        try:
            loaded = load_json(work / "contract.json")
            if isinstance(loaded, dict):
                contract = {**blank_contract(), **loaded}
        except Exception:
            pass
        try:
            loaded = load_json(work / "index.json")
            if isinstance(loaded, dict):
                for key in ("sources", "input_conflicts", "input_files"):
                    if isinstance(loaded.get(key), list):
                        index[key] = loaded[key]
        except Exception:
            pass
    if contract.get("case_id") in (None, "unknown-case") and getattr(args, "input", None):
        try:
            case_path = find_named(Path(args.input).resolve(), "case.json")
            case = load_json(case_path) if case_path else {}
            if isinstance(case, dict):
                contract = {"case_id": case_identifier(case), **contract_info(case)}
        except Exception:
            pass
    if not string_value(contract.get("case_id")):
        contract["case_id"] = "unknown-case"
    fields = contract.get("fields")
    contract["fields"] = [x for x in fields if isinstance(x, str)] if isinstance(fields, list) else []
    return index, contract


def emergency_partial(args, exc):
    """Last-resort CLI containment: no Python traceback and a best-effort partial."""
    index, contract = emergency_context(args)
    result = empty_result(index, contract)
    message = f"unexpected {type(exc).__name__}: {exc}"
    result["uncertainties"] = [{"code": "unexpected_main_exception", "description": message}]
    result["validation"] = {"valid": False, "errors": [message], "warnings": []}
    result["run_status"] = {
        "state": "partial", "reason": message,
        "manual_handoff": (
            "Inspect the named exception and the work/output filesystem paths and permissions. "
            "A recovery-result.json is a partial handoff, not a successful formal result; "
            "repair the failure and rerun the command."
        ),
    }
    work = Path(args.work).resolve() if getattr(args, "work", None) else None
    output = Path(args.output).resolve() if getattr(args, "output", None) else None
    recovery_path = None
    recovery_error = None
    try:
        recovery_path = write_result_with_recovery(result, output, work)
    except Exception as write_exc:
        recovery_error = f"{type(write_exc).__name__}: {write_exc}"
    return result, recovery_path, recovery_error


def main():
    args = make_parser().parse_args()
    try:
        args.func(args)
    except KGError as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2)
    except Exception as exc:
        _, recovery_path, recovery_error = emergency_partial(args, exc)
        report = {
            "status": "failed",
            "error": f"unexpected {type(exc).__name__}: {exc}",
            "recovery_result": str(recovery_path) if recovery_path else None,
        }
        if recovery_error:
            report["recovery_error"] = recovery_error
        print(json.dumps(report, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
