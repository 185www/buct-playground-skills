#!/usr/bin/env python3
"""Evidence-led academic PPT generation and surgical OOXML editing.

Run ``python ppt_workflow.py --help`` for the stable command interface.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from ooxml import (PPTXError, NS, R_EMBED, apply_operations, atomic_bytes, atomic_json,
                   diff_inventories, file_digest, inventory, parse, read_package, relationships,
                   serialize, write_package)


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def code_hashes() -> dict[str, str]:
    return {p.name: file_digest(p) for p in sorted(HERE.glob("*.py")) if p.is_file()}


def load_json(path: str | Path) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def require_dir(path: str | Path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def copy_file(src: str | Path, dst: str | Path) -> None:
    src, dst = Path(src), Path(dst)
    require_dir(dst.parent)
    atomic_bytes(dst, src.read_bytes())


def walk_json(obj: Any, path: str = "$"):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield path + "." + str(k), k, v
            yield from walk_json(v, path + "." + str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield path + f"[{i}]", str(i), v
            yield from walk_json(v, path + f"[{i}]")


def schema_default(schema: Any, key: str = "") -> Any:
    if not isinstance(schema, dict):
        return None
    if "default" in schema:
        return copy.deepcopy(schema["default"])
    if "const" in schema:
        return schema["const"]
    enum = schema.get("enum")
    if enum:
        if key == "status":
            for candidate in ("partial", "in_progress", "running"):
                if candidate in enum:
                    return candidate
        return enum[0]
    typ = schema.get("type")
    if isinstance(typ, list):
        typ = next((x for x in typ if x != "null"), "null")
    if typ == "object" or "properties" in schema:
        return {k: schema_default(v, k) for k, v in schema.get("properties", {}).items()}
    if typ == "array":
        return []
    if typ == "boolean":
        return False
    if typ == "number":
        return 0.0
    if typ == "integer":
        return 0
    if typ == "null":
        return None
    if key == "status":
        return "partial"
    if key in {"sources", "uncertainty", "change_records"}:
        return [] if key != "uncertainty" else ["Contract discovered; substantive work has not completed."]
    return ""


def initial_result(case: dict[str, Any]) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    case_id = case.get("case_id", case.get("id"))
    if not isinstance(case_id, str) or not case_id:
        raise PPTXError("case.json must contain a non-empty case_id (or id)")
    contract = case.get("output_contract", {})
    fields: list[str] = []
    body: dict[str, Any] = {}
    if isinstance(contract, dict) and ("properties" in contract or contract.get("type") == "object"):
        for key, schema in contract.get("properties", {}).items():
            fields.append(key)
            if key != "case_id":
                body[key] = schema_default(schema, key)
    elif isinstance(contract, dict) and isinstance(contract.get("fields"), list):
        for item in contract["fields"]:
            if isinstance(item, str):
                key, schema = item, {}
            else:
                key, schema = item["name"], item
            fields.append(key)
            if key != "case_id":
                body[key] = schema_default(schema, key)
    elif isinstance(contract, dict):
        for key, schema in contract.items():
            fields.append(key)
            if key != "case_id":
                body[key] = schema_default(schema, key)
    elif isinstance(contract, list):
        for key in contract:
            if not isinstance(key, str):
                raise PPTXError("List-form output_contract must contain field names")
            fields.append(key)
            if key != "case_id":
                body[key] = schema_default({}, key)
    else:
        raise PPTXError("Unsupported output_contract type")
    result = {"case_id": case_id}
    result.update(body)
    return result, fields, contract if isinstance(contract, (dict, list)) else {}


def discover(args: argparse.Namespace) -> None:
    inp, work, out = Path(args.input), require_dir(args.work), require_dir(args.output)
    case_path = inp / "case.json"
    task_path = inp / "task.md"
    if not case_path.is_file() or not task_path.is_file():
        raise PPTXError("Input discovery requires case.json and task.md")
    case = load_json(case_path)
    if not isinstance(case, dict):
        raise PPTXError("case.json must be an object")
    # Contract-first: persist a usable partial before expensive source processing.
    result, fields, contract = initial_result(case)
    atomic_json(out / "result.json", result)
    atomic_json(work / "result-contract.json", {"case_id": result["case_id"],
                "fields": fields, "output_contract": contract, "result_keys": list(result)})

    files = []
    for p in sorted(inp.rglob("*")):
        if p.is_file() and not p.is_symlink():
            files.append({"path": str(p.resolve()), "relative_path": str(p.relative_to(inp)),
                          "bytes": p.stat().st_size, "sha256": file_digest(p)})
    pptx = [f for f in files if f["relative_path"].lower().endswith(".pptx")]
    key_values = []
    for path, key, value in walk_json(case):
        lk = key.lower()
        if any(token in lk for token in ("audience", "duration", "minutes", "slide_count", "exact_slide",
                                         "language", "software", "office", "version", "template", "starting")):
            if isinstance(value, (str, int, float, bool)) or value is None:
                key_values.append({"json_path": path, "key": key, "value": value})
    templates = [f for f in pptx if "template" in f["relative_path"].lower()]
    starting = [f for f in pptx if any(x in f["relative_path"].lower()
                for x in ("starting", "start_deck", "input_deck", "adapt"))]
    for path, key, value in walk_json(case):
        if isinstance(value, str) and value.lower().endswith(".pptx"):
            match = next((f for f in pptx if value == f["relative_path"] or
                          Path(value).name == Path(f["relative_path"]).name), None)
            if match and match not in templates and match not in starting:
                (starting if "starting" in key.lower() or "deck" in key.lower() else templates).append(match)
    task_text = task_path.read_text(encoding="utf-8")
    discovery = {
        "case_id": result["case_id"], "case_path": str(case_path.resolve()), "task_path": str(task_path.resolve()),
        "input_files": files, "template_candidates": templates, "starting_deck_candidates": starting,
        "constraint_mentions": key_values, "task_sha256": file_digest(task_path),
        "task_explicit_constraints_excerpt": [line for line in task_text.splitlines()
            if re.search(r"audience|minute|slide count|exactly|starting deck|template|听众|分钟|页|模板", line, re.I)][:80],
        "status": "partial", "uncertainty": [
            "Constraint mentions are candidates, not permission to infer missing audience, duration, page count, language, template, or starting deck.",
            "No output-contract keys may be added during finalization.",
        ],
    }
    atomic_json(work / "discovery.json", discovery)
    # Populate provenance/uncertainty only when those original contract fields exist.
    if "sources" in result:
        result["sources"] = [{"path": f["relative_path"], "sha256": f["sha256"]} for f in files]
    if "uncertainty" in result:
        result["uncertainty"] = copy.deepcopy(discovery["uncertainty"])
    atomic_json(out / "result.json", result)
    print(json.dumps({"status": "partial", "case_id": result["case_id"], "result": str(out / "result.json"),
                      "templates": len(templates), "starting_decks": len(starting)}, ensure_ascii=False))


def load_work(work: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    discovery_path = work / "discovery.json"
    if not discovery_path.exists():
        raise PPTXError("Run discover first; result.json must be persisted before deck work")
    state_path = work / "state.json"
    state = load_json(state_path) if state_path.exists() else {"versions": {}, "head": None, "final": None}
    return load_json(discovery_path), state


def save_state(work: Path, state: dict[str, Any]) -> None:
    atomic_json(work / "state.json", state)


def require_not_final(state: dict[str, Any], action: str) -> None:
    if state.get("final"):
        raise PPTXError(f"{action} refused: output is already finalized as {state['final']}; "
                        "start a new work directory to continue iterating")


def version_dir(work: Path, version: str) -> Path:
    if not re.fullmatch(r"v\d{3,}", version):
        raise PPTXError("Invalid immutable version ID")
    return work / "versions" / version


def next_version(state: dict[str, Any]) -> str:
    nums = [int(k[1:]) for k in state["versions"]]
    return f"v{max(nums, default=0) + 1:03d}"


def register_version(work: Path, state: dict[str, Any], version: str, record: dict[str, Any]) -> None:
    if version in state["versions"]:
        raise PPTXError(f"Immutable version already exists: {version}")
    state["versions"][version] = record
    state["head"] = version
    state["final"] = None
    save_state(work, state)


def frozen_value(discovery: dict[str, Any], names: tuple[str, ...]) -> Any:
    """Return a unique explicit case value; conflicting mentions are not silently resolved."""
    mentions = [m for m in discovery.get("constraint_mentions", []) if m["key"] in names]
    root = [m for m in mentions if m.get("json_path") == "$." + m["key"]]
    selected = root or mentions
    values = []
    for m in selected:
        if m["value"] is not None and m["value"] not in values:
            values.append(m["value"])
    if len(values) > 1:
        raise PPTXError(f"Conflicting frozen constraint values for {names}; resolve from task before authoring")
    return values[0] if values else None


def validate_constraints_against_discovery(cons: dict[str, Any], discovery: dict[str, Any]) -> None:
    comparisons = [
        (("audience", "target_audience"), "audience", lambda x: x),
        (("language", "target_language"), "language", lambda x: x),
        (("slide_count", "exact_slide_count", "exact_slides"), "slide_count", int),
        (("target_software", "software"), "target_software", str),
        (("target_version", "software_version"), "target_version", str),
    ]
    for names, key, convert in comparisons:
        expected = frozen_value(discovery, names)
        if expected is not None and (key not in cons or convert(cons[key]) != convert(expected)):
            raise PPTXError(f"Frozen {key} mismatch: specification {cons.get(key)!r} != case {expected!r}")
    minutes = frozen_value(discovery, ("duration_minutes", "total_minutes"))
    seconds = frozen_value(discovery, ("duration_seconds", "total_seconds"))
    if minutes is not None and int(round(float(minutes) * 60)) != cons.get("total_seconds"):
        raise PPTXError("Frozen duration_minutes does not match specification total_seconds")
    if seconds is not None and int(seconds) != cons.get("total_seconds"):
        raise PPTXError("Frozen duration_seconds does not match specification total_seconds")


def source_registry(spec: dict[str, Any]) -> dict[str, Any]:
    registry = {}
    for src in spec.get("sources", []):
        sid, path = src.get("source_id"), src.get("path")
        if not sid or not path or not Path(path).is_file():
            raise PPTXError(f"Invalid or missing source: {src}")
        actual = file_digest(path)
        if src.get("sha256") != actual:
            raise PPTXError(f"Source hash mismatch for {sid}")
        if sid in registry:
            raise PPTXError(f"Duplicate source_id {sid}")
        registry[sid] = {**src, "path": str(Path(path).resolve()), "sha256": actual}
    if not registry:
        raise PPTXError("At least one hash-verified scientific source is required")
    return registry


def normalize_source_text(text: Any) -> str:
    """Normalize extraction artifacts without erasing scientific signs or numbers."""
    text = unicodedata.normalize("NFKC", str(text))
    text = text.translate(str.maketrans({"’": "'", "‘": "'", "–": "-", "—": "-", "−": "-"}))
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)
    text = re.sub(r"\s+", " ", text).strip().lower()
    text = re.sub(r"\s*([;:,.])\s*", r"\1", text)
    text = re.sub(r"\s*=\s*", "=", text)
    text = re.sub(r"\s+([\[\]()])", r"\1", text)
    text = re.sub(r"([\[\]()])\s+", r"\1", text)
    return text


def pdf_locator_page(source: dict[str, Any], locator: Any, context: str) -> int | None:
    if Path(source["path"]).suffix.lower() != ".pdf":
        return None
    if not isinstance(locator, str):
        raise PPTXError(f"{context}: PDF evidence needs a textual one-page locator")
    if re.search(r"\bPDF\s+pp?\.\s*\d+\s*(?:[-\u2013\u2014,/]|and|to)\s*\d+", locator, re.I):
        raise PPTXError(f"{context}: PDF locator must point to one page, not a page range or list")
    pages = [int(x) for x in re.findall(r"\bPDF\s+p\.\s*(\d+)\b", locator, re.I)]
    if len(pages) != 1:
        raise PPTXError(f"{context}: PDF locator must declare exactly one 'PDF p. N' page")
    return pages[0]


@lru_cache(maxsize=128)
def pdf_page_text(path: str, sha256: str, page_number: int) -> str:
    try:
        import fitz
    except ImportError as e:
        raise PPTXError("PDF evidence validation requires PyMuPDF==1.26.7") from e
    with fitz.open(path) as doc:
        if page_number < 1 or page_number > len(doc):
            raise PPTXError(f"Declared PDF page {page_number} is outside the {len(doc)}-page source")
        return doc[page_number - 1].get_text("text")


@lru_cache(maxsize=64)
def pdf_page_tables(path: str, sha256: str, page_number: int) -> tuple[tuple[tuple[str, ...], ...], ...]:
    """Return independently extracted table cells, not values supplied by the deck spec."""
    try:
        import fitz
    except ImportError as e:
        raise PPTXError("PDF table validation requires PyMuPDF==1.26.7") from e
    with fitz.open(path) as doc:
        if page_number < 1 or page_number > len(doc):
            raise PPTXError(f"Declared PDF page {page_number} is outside the {len(doc)}-page source")
        tables = doc[page_number - 1].find_tables().tables
        return tuple(tuple(tuple("" if cell is None else str(cell) for cell in row)
                           for row in table.extract()) for table in tables)


def source_numbers(text: Any) -> list[str]:
    return re.findall(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?", str(text))


def table_transcription_matches(quote: str, tables: tuple[tuple[tuple[str, ...], ...], ...]) -> bool:
    """Accept legacy row-wise table transcriptions only when every cell binding matches."""
    blocks = [b for b in re.split(r"\.\s+(?=[A-Za-z])", quote) if b.strip()]
    if not blocks:
        return False
    for block in blocks:
        block_norm = normalize_source_text(block)
        matched = False
        for table in tables:
            if not table:
                continue
            aliases: dict[int, str] = {}
            p_columns: set[int] = set()
            for row in table:
                for col, cell in enumerate(row):
                    normalized = normalize_source_text(cell)
                    group = re.match(r"([a-z][a-z0-9 _-]*?)\s*group\s*\(", normalized)
                    if group:
                        aliases[col] = group.group(1).strip()
                    if "p-value" in normalized:
                        p_columns.add(col)
            if not aliases:
                continue
            positions = []
            label_columns = set(range(min(set(aliases) | p_columns)))
            for col, alias in aliases.items():
                candidates = list(re.finditer(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", block_norm))
                match = next((m for m in candidates if re.match(r"[-+]?\d", block_norm[m.end():].lstrip())), None)
                if not match:
                    break
                positions.append((match.start(), match.end(), col))
            if len(positions) != len(aliases):
                continue
            positions.sort()
            expected_by_col = {}
            for i, (_, end, col) in enumerate(positions):
                next_start = positions[i + 1][0] if i + 1 < len(positions) else len(block_norm)
                p_match = re.search(r"\bp=", block_norm[end:])
                if p_match:
                    next_start = min(next_start, end + p_match.start())
                expected_by_col[col] = source_numbers(block_norm[end:next_start])
            p_match = re.search(r"\bp=([-+]?\d+(?:\.\d+)?)", block_norm)
            for row in table:
                labels = [normalize_source_text(re.sub(r"\s+[abc]$", "", row[col]))
                          for col in sorted(label_columns) if col < len(row)]
                labels = [x for x in labels if x]
                if not labels or not any(label in block_norm for label in labels):
                    continue
                if any(source_numbers(row[col]) != values for col, values in expected_by_col.items()):
                    continue
                if p_columns:
                    if not p_match or any(source_numbers(row[col]) != [p_match.group(1)] for col in p_columns):
                        continue
                matched = True
                break
            if matched:
                break
        if not matched:
            return False
    return True


def validate_source_quote(ev: dict[str, Any], source: dict[str, Any], context: str) -> None:
    page = pdf_locator_page(source, ev.get("locator"), context)
    if page is None:
        return
    quote = ev.get("quote")
    page_text = pdf_page_text(source["path"], source["sha256"], page)
    if normalize_source_text(quote) in normalize_source_text(page_text):
        return
    tables = pdf_page_tables(source["path"], source["sha256"], page)
    if table_transcription_matches(quote, tables):
        return
    raise PPTXError(f"{context}: normalized quote is not supported by declared PDF page {page}")


def validate_chart_evidence_coverage(slide: dict[str, Any]) -> None:
    chart = slide.get("chart")
    if not chart:
        return
    data_source = chart.get("data_source_id")
    evidence = slide.get("evidence") if isinstance(slide.get("evidence"), list) else []
    if data_source and not any(ev.get("source_id") == data_source for ev in evidence if isinstance(ev, dict)):
        raise PPTXError(f"{slide.get('slide_id')}: chart data_source_id must also appear in the slide evidence map")


def validate_evidence(items: Any, registry: dict[str, Any], slide_id: str) -> None:
    if not isinstance(items, list) or not items:
        raise PPTXError(f"{slide_id}: every slide needs minimum sufficient evidence")
    for ev in items:
        sid = ev.get("source_id")
        if sid not in registry:
            raise PPTXError(f"{slide_id}: unknown evidence source_id {sid}")
        if ev.get("sha256") != registry[sid]["sha256"]:
            raise PPTXError(f"{slide_id}: evidence source hash mismatch")
        if not ev.get("locator") or not ev.get("quote"):
            raise PPTXError(f"{slide_id}: evidence needs a precise locator and shortest sufficient original quote")
        validate_source_quote(ev, registry[sid], slide_id)


def validate_chart_source_binding(chart: dict[str, Any], source: dict[str, Any], slide_id: str) -> None:
    """Bind every category/series value to independently extracted PDF table cells."""
    page = pdf_locator_page(source, chart.get("data_locator"), f"{slide_id} chart")
    if page is None:
        raise PPTXError(f"{slide_id}: native chart binding currently requires a paginated PDF table source")
    validate_source_quote({"locator": chart["data_locator"], "quote": chart["data_quote"]}, source,
                          f"{slide_id} chart data_quote")
    tables = pdf_page_tables(source["path"], source["sha256"], page)
    categories = chart.get("categories", [])
    series = chart.get("series", [])
    scope_match = re.search(r"\b([A-Za-z][A-Za-z0-9]*)\s+rows?\b", chart["data_locator"])
    scope = normalize_source_text(scope_match.group(1)) if scope_match else None
    bindings = []
    for table_index, table in enumerate(tables):
        series_columns = {}
        for s in series:
            name = normalize_source_text(s.get("name", ""))
            columns = {col for row in table for col, cell in enumerate(row)
                       if re.search(r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])",
                                    normalize_source_text(cell))}
            if len(columns) != 1:
                series_columns = {}
                break
            series_columns[s["name"]] = columns.pop()
        if len(series_columns) != len(series):
            continue
        group = ""
        row_matches: dict[int, list[tuple[int, list[str]]]] = {i: [] for i in range(len(categories))}
        for row_index, row in enumerate(table):
            first = normalize_source_text(re.sub(r"\s+[abc]$", "", row[0] if row else ""))
            second = normalize_source_text(re.sub(r"\s+[abc]$", "", row[1] if len(row) > 1 else ""))
            if first:
                group = first
            combined = " ".join(x for x in (group, first, second) if x)
            for cat_index, category in enumerate(categories):
                cat = normalize_source_text(category)
                if cat not in combined or (scope and scope not in combined):
                    continue
                row_matches[cat_index].append((row_index, list(row)))
        if any(len(rows) != 1 for rows in row_matches.values()):
            continue
        candidate = []
        valid = True
        for cat_index, category in enumerate(categories):
            row_index, row = row_matches[cat_index][0]
            for s in series:
                col = series_columns[s["name"]]
                actual = source_numbers(row[col]) if col < len(row) else []
                if not actual or not math.isclose(float(s["values"][cat_index]), float(actual[0]),
                                                  rel_tol=0.0, abs_tol=1e-12):
                    valid = False
                    break
                candidate.append({"category": category, "series": s["name"], "table_row": row_index,
                                  "table_column": col, "source_cell": row[col]})
            if not valid:
                break
        if valid:
            bindings.append({"table_index": table_index, "pdf_page": page, "cells": candidate})
    if len(bindings) != 1:
        raise PPTXError(f"{slide_id}: chart category/series values do not have one unambiguous source row/column binding")
    chart["source_binding_validation"] = {"status": "verified", **bindings[0]}


def validate_spec(spec: dict[str, Any], discovery: dict[str, Any]) -> dict[str, Any]:
    if spec.get("case_id") != discovery["case_id"]:
        raise PPTXError("Deck specification case_id does not match discovered case")
    cons = spec.get("constraints", {})
    validate_constraints_against_discovery(cons, discovery)
    for key in ("audience", "language", "slide_count", "total_seconds"):
        if key not in cons or cons[key] in (None, ""):
            raise PPTXError(f"Frozen constraint missing from deck specification: {key}")
    if not isinstance(cons["slide_count"], int) or cons["slide_count"] < 1:
        raise PPTXError("slide_count must be a positive integer")
    if not isinstance(cons["total_seconds"], int) or cons["total_seconds"] < 1:
        raise PPTXError("total_seconds must be a positive integer planning estimate")
    slides = spec.get("slides", [])
    if len(slides) != cons["slide_count"]:
        raise PPTXError(f"Exact slide count violated: {len(slides)} != {cons['slide_count']}")
    if sum(s.get("time_seconds", 0) for s in slides) != cons["total_seconds"]:
        raise PPTXError("Per-slide planning times do not sum to frozen total_seconds")
    ids = [s.get("slide_id") for s in slides]
    if len(ids) != len(set(ids)) or any(not x for x in ids):
        raise PPTXError("slide_id values must be non-empty and unique")
    if len(discovery.get("template_candidates", [])) == 1:
        expected_template = Path(discovery["template_candidates"][0]["path"]).resolve()
        if Path(spec.get("template", "")).resolve() != expected_template:
            raise PPTXError("Specification template is not the case-provided template")
    registry = source_registry(spec)
    for slide in slides:
        validate_evidence(slide.get("evidence"), registry, slide["slide_id"])
        validate_chart_evidence_coverage(slide)
        if not slide.get("notes") or slide["notes"].strip() in (slide.get("body", "") if isinstance(slide.get("body"), str) else ""):
            raise PPTXError(f"{slide['slide_id']}: notes must add explanation/transition/limits, not repeat page text")
        chart = slide.get("chart")
        if chart:
            if not chart.get("data_source_id") or chart["data_source_id"] not in registry:
                raise PPTXError("Native chart requires a hash-registered data source")
            if not chart.get("data_locator") or not chart.get("data_quote"):
                raise PPTXError("Native chart requires exact data locator and original table quote")
            for series in chart.get("series", []):
                if len(series.get("values", [])) != len(chart.get("categories", [])):
                    raise PPTXError("Native chart categories/values length mismatch")
                if not series["values"] or any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x)
                                               for x in series["values"]):
                    raise PPTXError("Native chart values must be finite source numbers, never placeholder curves")
            if not chart.get("categories") or not chart.get("series"):
                raise PPTXError("Native chart requires non-empty categories and series")
            validate_chart_source_binding(chart, registry[chart["data_source_id"]], slide["slide_id"])
        image = slide.get("image")
        if image:
            if image.get("source_id") not in registry:
                raise PPTXError("Image source is not hash-registered")
            if not Path(image["path"]).is_file() or image.get("sha256") != file_digest(image["path"]):
                raise PPTXError("Image file missing or hash mismatch")
    return registry


def set_text_shape(shape: Any, text: str, size: int | None = None) -> None:
    shape.text_frame.clear()
    lines = text.split("\n") if isinstance(text, str) else list(text)
    for i, line in enumerate(lines):
        p = shape.text_frame.paragraphs[0] if i == 0 else shape.text_frame.add_paragraph()
        p.text = line
        if size:
            for run in p.runs:
                run.font.size = __import__("pptx").util.Pt(size)


def ratio_box(prs: Any, left: float, top: float, width: float, height: float) -> tuple[int, int, int, int]:
    return (int(prs.slide_width * left), int(prs.slide_height * top),
            int(prs.slide_width * width), int(prs.slide_height * height))


def shape_box(shape: Any) -> tuple[int, int, int, int]:
    return int(shape.left), int(shape.top), int(shape.width), int(shape.height)


def box_record(box: tuple[int, int, int, int]) -> dict[str, int]:
    return {"left": box[0], "top": box[1], "width": box[2], "height": box[3]}


def apply_box(shape: Any, box: tuple[int, int, int, int]) -> None:
    shape.left, shape.top, shape.width, shape.height = box


def split_slot(box: tuple[int, int, int, int]) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Split one real content slot; never use fixed inches or escape its boundaries."""
    x, y, w, h = box
    gap = int(w * 0.035)
    left_w = int((w - gap) * 0.48)
    return (x, y, left_w, h), (x + left_w + gap, y, w - left_w - gap, h)


def build_deck(spec: dict[str, Any], out_path: Path) -> list[dict[str, Any]]:
    try:
        from pptx import Presentation
        from pptx.chart.data import CategoryChartData
        from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
        from pptx.util import Inches, Pt
        from PIL import Image
    except ImportError as e:
        raise PPTXError("generate requires python-pptx>=1.0,<1.1 and Pillow; edit/discovery remain OOXML-only") from e
    template = Path(spec["template"])
    if not template.is_file() or spec.get("template_sha256") != file_digest(template):
        raise PPTXError("Real template missing or template_sha256 mismatch")
    prs = Presentation(str(template))
    if prs.slides:
        raise PPTXError("Generation template must contain master/layouts but no pre-existing slides; use edit for a starting deck")
    prs.core_properties.title = spec.get("title", "Academic presentation")
    prs.core_properties.subject = "Evidence-led academic presentation"
    geometry_records = []
    for idx, slide_spec in enumerate(spec["slides"], 1):
        layout_ref = slide_spec.get("layout", 1 if idx > 1 else 0)
        if isinstance(layout_ref, int):
            if layout_ref < 0 or layout_ref >= len(prs.slide_layouts):
                raise PPTXError(f"Template layout index unavailable: {layout_ref}")
            layout = prs.slide_layouts[layout_ref]
            layout_name = layout.name
        else:
            matches = [x for x in prs.slide_layouts if x.name == layout_ref]
            if len(matches) != 1:
                raise PPTXError(f"Template layout name missing or ambiguous: {layout_ref}")
            layout = matches[0]
            layout_name = layout.name
        slide = prs.slides.add_slide(layout)
        slide._element.cSld.set("name", slide_spec["slide_id"])
        from pptx.enum.shapes import PP_PLACEHOLDER
        title_types = {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE}
        content_types = {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT, PP_PLACEHOLDER.SUBTITLE,
                         PP_PLACEHOLDER.PICTURE}
        title_layout = next((p for p in layout.placeholders if p.placeholder_format.type in title_types), None)
        title = slide.shapes.title
        title_origin = "layout-title-placeholder"
        if title is None:
            title_box = shape_box(title_layout) if title_layout is not None else ratio_box(prs, .05, .04, .90, .12)
            title = slide.shapes.add_textbox(*title_box)
            title_origin = "layout-title-placeholder" if title_layout is not None else "page-ratio-fallback"
        title.name = "claim-title"
        title_size = max(18, min(30, round(shape_box(title)[3] / prs.slide_height * 200)))
        set_text_shape(title, slide_spec["title"], title_size)
        body_text = slide_spec.get("body", "")
        if isinstance(body_text, list):
            body_text = "\n".join(body_text)
        content = [p for p in slide.placeholders if p.placeholder_format.type in content_types and p != title]
        text_slots = [p for p in content if p.placeholder_format.type != PP_PLACEHOLDER.PICTURE and p.has_text_frame]
        picture_slots = [p for p in content if p.placeholder_format.type == PP_PLACEHOLDER.PICTURE]
        has_visual = bool(slide_spec.get("chart") or slide_spec.get("image") or slide_spec.get("table"))
        # Caption/body slots take precedence over generic OBJECT slots for page text.
        caption_slots = [p for p in text_slots
                         if p.placeholder_format.type in {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.SUBTITLE}]
        body = caption_slots[0] if caption_slots else (text_slots[0] if text_slots else None)
        visual_slot = None
        geometry_origin = "layout-placeholders"
        if has_visual:
            if picture_slots:
                visual_slot = picture_slots[0]
                visual_box = shape_box(visual_slot)
                if body is None:
                    body_box, visual_box = split_slot(visual_box)
                    apply_box(visual_slot, visual_box)
                    body = slide.shapes.add_textbox(*body_box)
                    geometry_origin = "single-picture-placeholder-split"
            else:
                other = [p for p in content if p != body]
                visual_slot = next((p for p in other if p.placeholder_format.type == PP_PLACEHOLDER.OBJECT),
                                   other[0] if other else None)
                if visual_slot is not None:
                    visual_box = shape_box(visual_slot)
                    if body is None:
                        body_box, visual_box = split_slot(visual_box)
                        apply_box(visual_slot, visual_box)
                        body = slide.shapes.add_textbox(*body_box)
                        geometry_origin = "single-content-placeholder-split"
                elif body is not None:
                    body_box, visual_box = split_slot(shape_box(body))
                    apply_box(body, body_box)
                    geometry_origin = "single-layout-content-placeholder-split"
                else:
                    body_box = ratio_box(prs, .05, .18, .40, .65)
                    visual_box = ratio_box(prs, .50, .18, .45, .65)
                    body = slide.shapes.add_textbox(*body_box)
                    geometry_origin = "page-ratio-fallback-no-content-slot"
        else:
            visual_box = None
            if body is None:
                body_box = ratio_box(prs, .06, .20, .88, .62)
                body = slide.shapes.add_textbox(*body_box)
                geometry_origin = "page-ratio-fallback-no-body-slot"
        body.name = "page-body"
        body_box = shape_box(body)
        base_size = 17 if has_visual else 20
        body_size = max(12, min(22, round(base_size * min(1.15, body_box[2] / max(1, prs.slide_width * .38)))))
        set_text_shape(body, body_text, body_size)
        if slide_spec.get("chart"):
            c = slide_spec["chart"]
            data = CategoryChartData()
            data.categories = c["categories"]
            for series in c["series"]:
                data.add_series(series["name"], series["values"])
            x, y, cx, cy = visual_box
            shape = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, x, y, cx, cy, data)
            shape.name = "native-evidence-chart"
            chart = shape.chart
            chart.has_title = True
            chart.chart_title.text_frame.text = c["title"]
            chart.has_legend = True
            chart.legend.position = XL_LEGEND_POSITION.BOTTOM
            chart.legend.include_in_layout = False
            chart.value_axis.has_major_gridlines = True
            if c.get("value_axis_title"):
                chart.value_axis.has_title = True
                chart.value_axis.axis_title.text_frame.text = c["value_axis_title"]
            chart.category_axis.tick_labels.font.size = Pt(10)
            chart.value_axis.tick_labels.font.size = Pt(10)
        if slide_spec.get("image"):
            im = slide_spec["image"]
            box = visual_box
            with Image.open(im["path"]) as img:
                iw, ih = img.size
            ratio = min(box[2] / iw, box[3] / ih)
            w, h = int(iw * ratio), int(ih * ratio)
            left, top = box[0] + (box[2] - w) // 2, box[1] + (box[3] - h) // 2
            pic = slide.shapes.add_picture(im["path"], left, top, width=w, height=h)
            pic.name = "source-figure-aspect-preserved"
        if slide_spec.get("table"):
            t = slide_spec["table"]
            rows = t.get("rows")
            if not rows or not all(len(r) == len(rows[0]) for r in rows):
                raise PPTXError("Native table rows must be non-empty and rectangular")
            shape = slide.shapes.add_table(len(rows), len(rows[0]), *visual_box)
            shape.name = "native-evidence-table"
            for r, row in enumerate(rows):
                for col, value in enumerate(row):
                    shape.table.cell(r, col).text = str(value)
                    for p in shape.table.cell(r, col).text_frame.paragraphs:
                        for run in p.runs:
                            run.font.size = Pt(11)
        # Reuse real footer/slide-number geometry when supplied; only blank templates use ratios.
        slot_geometry = {}
        for kind, name, text, fallback in (
                (PP_PLACEHOLDER.FOOTER, "source-footer",
                 slide_spec.get("footer", "Evidence: see per-slide evidence record"), ratio_box(prs, .05, .92, .83, .045)),
                (PP_PLACEHOLDER.SLIDE_NUMBER, "slide-number", str(idx), ratio_box(prs, .91, .92, .04, .045))):
            layout_slot = next((p for p in layout.placeholders if p.placeholder_format.type == kind), None)
            existing = next((p for p in slide.placeholders if layout_slot is not None and
                             p.placeholder_format.idx == layout_slot.placeholder_format.idx), None)
            box = shape_box(layout_slot) if layout_slot is not None else fallback
            slot = existing if existing is not None else slide.shapes.add_textbox(*box)
            if existing is not None:
                apply_box(slot, box)
            slot.name = name
            set_text_shape(slot, text, 9)
            slot_geometry[name] = box_record(box)
        notes = slide.notes_slide.notes_text_frame
        if notes is None:
            raise PPTXError("Template/engine did not provide an editable notes body")
        notes.text = slide_spec["notes"]
        geometry_records.append({"slide_id": slide_spec["slide_id"], "layout": layout_name,
                                 "slide_width": prs.slide_width, "slide_height": prs.slide_height,
                                 "geometry_origin": geometry_origin, "title": box_record(shape_box(title)),
                                 "body": box_record(body_box), "visual": box_record(visual_box) if visual_box else None,
                                 **slot_geometry})
    require_dir(out_path.parent)
    tmp = out_path.with_suffix(".tmp.pptx")
    prs.save(str(tmp))
    # python-pptx may add a default notes theme (theme2.xml) with Calibri.
    # Propagate the actual template's theme schemes instead of accepting a silent fallback.
    generated_parts, _ = read_package(tmp)
    template_parts, _ = read_package(template)
    template_theme_names = sorted(n for n in template_parts if n.startswith("ppt/theme/") and n.endswith(".xml"))
    if not template_theme_names:
        raise PPTXError("Real template has no theme part")
    source_theme = parse(template_parts[template_theme_names[0]])
    source_font = source_theme.find(".//a:fontScheme", namespaces=NS)
    source_colors = source_theme.find(".//a:clrScheme", namespaces=NS)
    themed = {}
    for name in generated_parts:
        if name.startswith("ppt/theme/") and name.endswith(".xml"):
            root = parse(generated_parts[name])
            for tag, source in (("fontScheme", source_font), ("clrScheme", source_colors)):
                if source is None:
                    continue
                target = root.find(f".//a:{tag}", namespaces=NS)
                if target is not None:
                    target.getparent().replace(target, copy.deepcopy(source))
            themed[name] = serialize(root)
    write_package(tmp, out_path, themed)
    tmp.unlink()
    return geometry_records


def save_evidence(vdir: Path, spec_slides: list[dict[str, Any]]) -> None:
    for s in spec_slides:
        atomic_json(vdir / "evidence" / f"{s['slide_id']}.json", {
            "slide_id": s["slide_id"], "semantic_anchors": s.get("semantic_anchors", []),
            "evidence": s["evidence"], "speaker_notes": s["notes"],
            "time_seconds_planning_estimate": s["time_seconds"],
            "chart_data_binding": ({
                "source_id": s["chart"]["data_source_id"],
                "source_sha256": next(x["sha256"] for x in s["evidence"] if x["source_id"] == s["chart"]["data_source_id"]),
                "locator": s["chart"]["data_locator"], "original_quote": s["chart"]["data_quote"],
                "categories": s["chart"]["categories"], "series": s["chart"]["series"],
                "source_binding_validation": copy.deepcopy(s["chart"].get("source_binding_validation")),
            } if s.get("chart") else None),
            "image_binding": copy.deepcopy(s.get("image")) if s.get("image") else None,
        })
        (vdir / "notes").mkdir(parents=True, exist_ok=True)
        atomic_bytes(vdir / "notes" / f"{s['slide_id']}.txt", (s["notes"] + "\n").encode("utf-8"))


def copy_evidence(src: Path, dst: Path) -> None:
    for kind in ("evidence", "notes"):
        if (src / kind).exists():
            shutil.copytree(src / kind, dst / kind, dirs_exist_ok=True)


def import_baseline(args: argparse.Namespace) -> None:
    """Register an existing starting deck byte-for-byte; never rebuild it."""
    work, out = Path(args.work), require_dir(args.output)
    discovery, state = load_work(work)
    if state["versions"]:
        raise PPTXError("import-baseline requires a clean work directory")
    spec = load_json(args.spec)
    if spec.get("case_id") != discovery["case_id"]:
        raise PPTXError("Edit specification case_id does not match discovered case")
    cons = spec.get("constraints", {})
    validate_constraints_against_discovery(cons, discovery)
    for key in ("audience", "language", "slide_count", "total_seconds"):
        if key not in cons or cons[key] in (None, ""):
            raise PPTXError(f"Frozen edit constraint missing: {key}")
    if len(spec.get("slides", [])) != cons["slide_count"]:
        raise PPTXError("Edit specification does not match frozen exact slide count")
    if sum(s.get("time_seconds", 0) for s in spec["slides"]) != cons["total_seconds"]:
        raise PPTXError("Edit timing plan does not sum to frozen total_seconds")
    registry = source_registry(spec)
    starting = Path(args.deck)
    if len(discovery.get("starting_deck_candidates", [])) == 1:
        expected_start = Path(discovery["starting_deck_candidates"][0]["path"]).resolve()
        if starting.resolve() != expected_start:
            raise PPTXError("Supplied deck is not the case-provided starting deck")
    if not starting.is_file() or spec.get("starting_deck_sha256") != file_digest(starting):
        raise PPTXError("Starting deck is missing or its SHA-256 differs from the edit specification")
    version = "v001"
    vdir = require_dir(version_dir(work, version))
    deck = vdir / "deck.pptx"
    copy_file(starting, deck)
    if file_digest(deck) != file_digest(starting):
        raise PPTXError("Starting deck copy is not byte-identical")
    inv = inventory(deck)
    if inv["slide_count"] != cons["slide_count"]:
        raise PPTXError("Starting deck violates frozen exact slide count")
    by_id = {s["slide_id"]: s for s in inv["slides"]}
    for s in spec["slides"]:
        validate_evidence(s.get("evidence"), registry, s["slide_id"])
        validate_chart_evidence_coverage(s)
        actual = by_id.get(s["slide_id"])
        if actual is None:
            raise PPTXError(f"Edit specification target is absent from starting deck: {s['slide_id']}")
        if s.get("notes") is not None and s["notes"] != actual["notes_text"]:
            raise PPTXError(f"Notes specification differs from actual starting deck notes: {s['slide_id']}")
        s["notes"] = actual["notes_text"]
    atomic_json(work / "sources.json", registry)
    atomic_json(vdir / "edit-spec.json", spec)
    atomic_json(vdir / "inventory.json", inv)
    save_evidence(vdir, spec["slides"])
    atomic_json(vdir / "timing-plan.json", {"planning_estimate": True, "not_a_rehearsal_measurement": True,
                "total_seconds": cons["total_seconds"],
                "slides": [{"slide_id": s["slide_id"], "seconds": s["time_seconds"]} for s in spec["slides"]]})
    record = {"version": version, "parent": None, "kind": "import-starting-deck", "created_at": utcnow(),
              "deck": f"versions/{version}/deck.pptx", "code_sha256": code_hashes(), "sha256": file_digest(deck), "accepted": False, "review_status": "candidate",
              "constraints": cons, "starting_deck_sha256": file_digest(starting),
              "starting_deck_preserved_byte_identical": True, "slide_count": inv["slide_count"]}
    register_version(work, state, version, record)
    copy_file(deck, out / "working.pptx")
    atomic_json(out / "working-version.json", {"version": version, "sha256": record["sha256"], "status": "partial"})
    print(json.dumps({"version": version, "imported_without_rebuild": True, "sha256": record["sha256"]}))


def generate(args: argparse.Namespace) -> None:
    work, out = Path(args.work), require_dir(args.output)
    discovery, state = load_work(work)
    if state["versions"]:
        raise PPTXError("generate creates only baseline v001 in a clean work directory; use apply for existing decks")
    spec = load_json(args.spec)
    registry = validate_spec(spec, discovery)
    version = "v001"
    vdir = version_dir(work, version)
    require_dir(vdir)
    deck = vdir / "deck.pptx"
    geometry = build_deck(spec, deck)
    atomic_json(vdir / "layout-geometry.json", {"slide_size": {"width": geometry[0]["slide_width"],
                "height": geometry[0]["slide_height"]}, "slides": geometry})
    atomic_json(vdir / "deck-spec.json", spec)
    atomic_json(work / "sources.json", registry)
    save_evidence(vdir, spec["slides"])
    inv = inventory(deck)
    atomic_json(vdir / "inventory.json", inv)
    atomic_json(vdir / "timing-plan.json", {"planning_estimate": True, "not_a_rehearsal_measurement": True,
                "total_seconds": spec["constraints"]["total_seconds"],
                "slides": [{"slide_id": s["slide_id"], "seconds": s["time_seconds"]} for s in spec["slides"]]})
    record = {"version": version, "parent": None, "kind": "generate", "created_at": utcnow(),
              "deck": f"versions/{version}/deck.pptx", "code_sha256": code_hashes(), "sha256": file_digest(deck), "accepted": False, "review_status": "candidate",
              "constraints": spec["constraints"], "template_sha256": spec["template_sha256"],
              "slide_count": inv["slide_count"]}
    register_version(work, state, version, record)
    copy_file(deck, out / "working.pptx")
    atomic_json(out / "working-version.json", {"version": version, "sha256": record["sha256"], "status": "partial"})
    print(json.dumps({"version": version, "pptx": str(deck), "sha256": record["sha256"]}))


def get_version(work: Path, state: dict[str, Any], version: str | None) -> tuple[str, dict[str, Any], Path]:
    version = version or state.get("head")
    if version not in state["versions"]:
        raise PPTXError(f"Unknown version {version}")
    rec = state["versions"][version]
    vdir = version_dir(work, version)
    deck = vdir / "deck.pptx"
    if not deck.is_file() or file_digest(deck) != rec["sha256"]:
        raise PPTXError(f"Immutable deck missing or modified: {version}")
    return version, rec, vdir


def update_slide_evidence(work: Path, base_dir: Path, new_dir: Path, patch: dict[str, Any]) -> None:
    copy_evidence(base_dir, new_dir)
    registry = load_json(work / "sources.json")
    maps = patch.get("evidence_map", [])
    if not isinstance(maps, list):
        raise PPTXError("evidence_map must be a list")
    by_id = {m.get("slide_id"): m for m in maps}
    for sid in patch["target_slide_ids"]:
        if sid not in by_id:
            raise PPTXError(f"Target {sid} lacks an explicit evidence/semantic-anchor map")
        m = by_id[sid]
        validate_evidence(m.get("evidence"), registry, sid)
        if not isinstance(m.get("semantic_anchors"), list) or not m["semantic_anchors"]:
            raise PPTXError(f"Target {sid} needs preserved semantic anchors")
        old = load_json(base_dir / "evidence" / f"{sid}.json") if (base_dir / "evidence" / f"{sid}.json").exists() else {}
        notes = m.get("speaker_notes")
        if notes is None:
            notes_ops = [o["new_text"] for o in patch["operations"] if o.get("op") == "replace_notes" and o.get("slide_id") == sid]
            notes = notes_ops[-1] if notes_ops else old.get("speaker_notes", "")
        atomic_json(new_dir / "evidence" / f"{sid}.json", {
            "slide_id": sid, "semantic_anchors": m["semantic_anchors"], "evidence": m["evidence"],
            "speaker_notes": notes, "time_seconds_planning_estimate": old.get("time_seconds_planning_estimate"),
            "chart_data_binding": copy.deepcopy(old.get("chart_data_binding")),
            "image_binding": copy.deepcopy(old.get("image_binding")),
            "previous_evidence_sha256": old.get("evidence") and __import__("hashlib").sha256(
                json.dumps(old["evidence"], sort_keys=True).encode()).hexdigest(),
        })
        if notes:
            atomic_bytes(new_dir / "notes" / f"{sid}.txt", (notes + "\n").encode("utf-8"))


def apply_patch(args: argparse.Namespace) -> None:
    work, out = Path(args.work), require_dir(args.output)
    discovery, state = load_work(work)
    patch = load_json(args.patch)
    base_id, base_rec, base_dir = get_version(work, state, patch.get("base_version"))
    if base_id != state["head"]:
        raise PPTXError("Patches must apply to the current head; rollback explicitly before editing an older version")
    if not base_rec.get("accepted"):
        raise PPTXError("Patches require an accepted baseline/head; render and review it before further editing")
    if patch.get("base_sha256") != base_rec["sha256"]:
        raise PPTXError("Full-deck precondition hash mismatch; no patch applied")
    parts, _ = read_package(base_dir / "deck.pptx")
    modified, oprecords = apply_operations(parts, patch)
    # Validate all semantic/evidence records before creating a candidate directory.
    registry = load_json(work / "sources.json")
    maps = patch.get("evidence_map", [])
    by_map = {m.get("slide_id"): m for m in maps} if isinstance(maps, list) else {}
    for sid in patch["target_slide_ids"]:
        m = by_map.get(sid)
        if not m:
            raise PPTXError(f"Target {sid} lacks an explicit evidence/semantic-anchor map")
        validate_evidence(m.get("evidence"), registry, sid)
        if not isinstance(m.get("semantic_anchors"), list) or not m["semantic_anchors"]:
            raise PPTXError(f"Target {sid} needs preserved semantic anchors")
    for op in patch["operations"]:
        if op.get("op") in {"replace_text", "replace_notes", "replace_chart_title"}:
            validate_evidence(op.get("evidence"), registry, op.get("slide_id", "unknown-slide"))
    require_not_final(state, "apply")
    version = next_version(state)
    vdir = version_dir(work, version)
    if vdir.exists():
        raise PPTXError(f"Refusing to reuse stale candidate directory: {vdir}")
    require_dir(vdir)
    deck = vdir / "deck.pptx"
    write_package(base_dir / "deck.pptx", deck, modified)
    after_hash = file_digest(deck)
    before_inv, after_inv = load_json(base_dir / "inventory.json"), inventory(deck)
    diff = diff_inventories(before_inv, after_inv, patch["target_slide_ids"])
    if diff["unexpected_non_target_changes"]:
        raise PPTXError("Non-target slide changed; candidate rejected")
    if before_inv["slide_count"] != after_inv["slide_count"]:
        raise PPTXError("Slide count changed on surgical edit path")
    atomic_json(vdir / "inventory.json", after_inv)
    atomic_json(vdir / "patch.json", patch)
    atomic_json(vdir / "diff.json", diff)
    update_slide_evidence(work, base_dir, vdir, patch)
    if (base_dir / "timing-plan.json").exists():
        copy_file(base_dir / "timing-plan.json", vdir / "timing-plan.json")
    change = {
        "patch_id": patch.get("patch_id"), "instruction": patch.get("instruction"),
        "instruction_source": patch.get("instruction_source"), "reason": patch.get("reason"),
        "base_version": base_id, "base_sha256": base_rec["sha256"], "candidate_version": version,
        "candidate_sha256": after_hash, "targets": patch["target_slide_ids"],
        "operations": oprecords, "actual_changed_parts": diff["changed_parts"],
        "validation": {"non_target_slides_unchanged": diff["unchanged_non_target_verified"],
                       "slide_count_preserved": True, "status": "candidate_pending_render_and_semantic_review"},
        "created_at": utcnow(),
    }
    atomic_json(vdir / "change-record.json", change)
    record = {"version": version, "parent": base_id, "kind": "edit", "created_at": utcnow(),
              "deck": f"versions/{version}/deck.pptx", "code_sha256": code_hashes(), "sha256": after_hash, "accepted": False, "review_status": "candidate",
              "constraints": base_rec["constraints"], "slide_count": after_inv["slide_count"],
              "target_slide_ids": patch["target_slide_ids"]}
    register_version(work, state, version, record)
    copy_file(deck, out / "working.pptx")
    atomic_json(out / "working-version.json", {"version": version, "sha256": after_hash, "status": "partial"})
    print(json.dumps({"version": version, "sha256": after_hash, "changed_parts": diff["changed_parts"]}))


def command_record(cmd: list[str], cwd: Path | None = None) -> dict[str, Any]:
    start = time.monotonic()
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, text=True, capture_output=True)
    return {"command": cmd, "cwd": str(cwd) if cwd else None, "exit_code": proc.returncode,
            "elapsed_seconds": round(time.monotonic() - start, 3), "stdout": proc.stdout,
            "stderr": proc.stderr, "recorded_at": utcnow()}


def render(args: argparse.Namespace) -> None:
    work, out = Path(args.work), require_dir(args.output)
    _, state = load_work(work)
    version, rec, vdir = get_version(work, state, args.version)
    engine = shutil.which(args.engine or "libreoffice") or shutil.which("soffice")
    if not engine:
        raise PPTXError("No real LibreOffice rendering engine found; PPTX retained but PDF/PNG status remains partial")
    engine_version = subprocess.run([engine, "--version"], text=True, capture_output=True).stdout.strip()
    rdir = require_dir(vdir / "render")
    profile = Path(tempfile.mkdtemp(prefix="lo-profile-", dir=str(work)))
    commands = []
    try:
        cmd = [engine, "--headless", f"-env:UserInstallation={profile.resolve().as_uri()}",
               "--convert-to", "pdf", "--outdir", str(rdir), str(vdir / "deck.pptx")]
        result = command_record(cmd)
        commands.append(result)
        if result["exit_code"] != 0:
            raise PPTXError("LibreOffice PDF export failed: " + result["stderr"][-1000:])
        produced = rdir / "deck.pdf"
        if not produced.exists():
            raise PPTXError("LibreOffice returned success but PDF is absent")
        pages_dir = require_dir(rdir / "pages")
        cmd2 = ["pdftoppm", "-png", "-r", "120", str(produced), str(pages_dir / "page")]
        result2 = command_record(cmd2)
        commands.append(result2)
        if result2["exit_code"] != 0:
            raise PPTXError("PDF to page-PNG rendering failed: " + result2["stderr"][-1000:])
        pages = sorted(pages_dir.glob("page-*.png"))
        info = subprocess.run(["pdfinfo", str(produced)], text=True, capture_output=True)
        m = re.search(r"^Pages:\s+(\d+)", info.stdout, re.M)
        pdf_pages = int(m.group(1)) if m else 0
        if pdf_pages != rec["slide_count"] or len(pages) != rec["slide_count"]:
            raise PPTXError(f"Render page count mismatch: slides={rec['slide_count']} pdf={pdf_pages} png={len(pages)}")
        fonts = subprocess.run(["pdffonts", str(produced)], text=True, capture_output=True)
        parts, _ = read_package(vdir / "deck.pptx")
        requested_fonts = set()
        for name, data in parts.items():
            if name.startswith("ppt/") and name.endswith(".xml"):
                root = parse(data)
                for font_node in root.xpath(".//a:latin | .//a:ea | .//a:cs", namespaces=NS):
                    face = font_node.get("typeface", "")
                    if face and not face.startswith("+"):
                        requested_fonts.add(face)
        fc = subprocess.run(["fc-list", ":", "family"], text=True, capture_output=True)
        available = {fam.strip().lower() for line in fc.stdout.splitlines() for fam in line.split(",") if fam.strip()}
        missing_fonts = sorted(f for f in requested_fonts if f.lower() not in available)
        font_checks = {"requested_fonts": sorted(requested_fonts), "missing_fonts": missing_fonts,
                       "fc_list_exit_code": fc.returncode,
                       "status": "missing" if missing_fonts or fc.returncode else "available"}
        required_name = rec["constraints"].get("target_software")
        required_version = str(rec["constraints"].get("target_version", ""))
        actual_name = "LibreOffice" if "LibreOffice" in engine_version else engine_version
        actual_ver_match = re.search(r"(\d+(?:\.\d+)+)", engine_version)
        actual_version = actual_ver_match.group(1) if actual_ver_match else ""
        compatible = bool(required_name and required_version and required_name.lower() in actual_name.lower()
                          and required_version == actual_version)
        manifest = {
            "version": version, "deck_sha256": rec["sha256"], "pdf_sha256": file_digest(produced),
            "code_sha256": code_hashes(),
            "page_png_sha256": {p.name: file_digest(p) for p in pages},
            "required_software": required_name, "required_version": required_version,
            "actual_engine_path": engine, "actual_engine_version": engine_version,
            "actual_engine_name": actual_name, "actual_engine_numeric_version": actual_version,
            "target_software_compatibility": "verified" if compatible else "unverified",
            "pdf_pages": pdf_pages, "png_pages": len(pages), "commands": commands,
            "pdf_fonts": fonts.stdout.splitlines(), "font_checks": font_checks,
            "visual_semantic_review": "required_separately",
            "python": sys.version, "platform": platform.platform(),
        }
        atomic_json(rdir / "render-manifest.json", manifest)
        copy_file(vdir / "deck.pptx", out / "working.pptx")
        copy_file(produced, out / "working.pdf")
        require_dir(out / "working-pages")
        for old in (out / "working-pages").glob("page-*.png"):
            old.unlink()
        for p in pages:
            copy_file(p, out / "working-pages" / p.name)
        atomic_json(out / "working-version.json", {"version": version, "sha256": rec["sha256"],
                    "status": "partial", "render_manifest": manifest})
        print(json.dumps({"version": version, "pdf_pages": pdf_pages, "png_pages": len(pages),
                          "target_compatibility": manifest["target_software_compatibility"]}))
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def audit(args: argparse.Namespace) -> None:
    work = Path(args.work)
    _, state = load_work(work)
    version, rec, vdir = get_version(work, state, args.version)
    inv = load_json(vdir / "inventory.json")
    errors, warnings = [], []
    if inv["slide_count"] != rec["constraints"]["slide_count"]:
        errors.append("Frozen exact slide count mismatch")
    for slide in inv["slides"]:
        if not slide["notes_text"].strip():
            errors.append(f"Missing speaker notes: {slide['slide_id']}")
        evpath = vdir / "evidence" / f"{slide['slide_id']}.json"
        if not evpath.exists():
            errors.append(f"Missing evidence map: {slide['slide_id']}")
        for obj in slide["objects"]:
            if obj["kind"] == "graphicFrame" and obj["graphic_uri"].endswith("/chart") and not obj["chart_relationship"]:
                errors.append(f"Chart relationship missing: {slide['slide_id']}/{obj['object_name']}")
    # Compare native object types with the imported/generated baseline, not merely ZIP openability.
    baseline_id = min(state["versions"], key=lambda x: int(x[1:]))
    baseline_inv = load_json(version_dir(work, baseline_id) / "inventory.json")
    baseline_slides = {s["slide_part"]: s for s in baseline_inv["slides"]}
    for current in inv["slides"]:
        base = baseline_slides.get(current["slide_part"])
        if not base:
            errors.append(f"Slide part appeared on edit path: {current['slide_part']}")
            continue
        base_objects = {(o["object_id"], o["object_name"]): o for o in base["objects"]}
        current_objects = {(o["object_id"], o["object_name"]): o for o in current["objects"]}
        for key, obj in base_objects.items():
            now = current_objects.get(key)
            if obj["graphic_uri"] and (not now or now["graphic_uri"] != obj["graphic_uri"]):
                errors.append(f"Native graphic/SmartArt/table type lost: {current['slide_id']}/{key[1]}")
            if obj["chart_relationship"] and (not now or not now["chart_relationship"]):
                errors.append(f"Native editable chart lost: {current['slide_id']}/{key[1]}")
    for group in ("charts", "embeddings", "diagrams", "other_special"):
        missing = set(baseline_inv["special_parts"].get(group, {})) - set(inv["special_parts"].get(group, {}))
        if missing:
            errors.append(f"Special Office parts missing from {group}: {sorted(missing)}")
    # Check picture shape aspect against source pixels, accounting for explicit source cropping.
    image_checks = []
    try:
        import io
        from PIL import Image
        parts, _ = read_package(vdir / "deck.pptx")
        for slide in inv["slides"]:
            root = parse(parts[slide["slide_part"]])
            _, _, rels = relationships(parts, slide["slide_part"])
            for pic in root.xpath(".//p:pic", namespaces=NS):
                name_nodes = pic.xpath("./p:nvPicPr/p:cNvPr", namespaces=NS)
                name = name_nodes[0].get("name", "") if name_nodes else ""
                blip = pic.find("p:blipFill/a:blip", namespaces=NS)
                xfrm = pic.find("p:spPr/a:xfrm", namespaces=NS)
                if blip is None or xfrm is None:
                    continue
                rid = blip.get(R_EMBED)
                ext = xfrm.find("a:ext", namespaces=NS)
                if rid not in rels or ext is None:
                    errors.append(f"Picture relationship/geometry missing: {slide['slide_id']}/{name}")
                    continue
                media = rels[rid]["part"]
                with Image.open(io.BytesIO(parts[media])) as im:
                    iw, ih = im.size
                src = pic.find("p:blipFill/a:srcRect", namespaces=NS)
                crop = {k: float(src.get(k, "0")) / 100000.0 if src is not None else 0.0 for k in ("l", "r", "t", "b")}
                effective_w = iw * max(1e-9, 1 - crop["l"] - crop["r"])
                effective_h = ih * max(1e-9, 1 - crop["t"] - crop["b"])
                source_aspect = effective_w / effective_h
                shape_aspect = int(ext.get("cx")) / int(ext.get("cy"))
                rel_error = abs(shape_aspect - source_aspect) / source_aspect
                image_checks.append({"slide_id": slide["slide_id"], "object_name": name, "media": media,
                                     "crop": crop, "source_aspect_after_crop": source_aspect,
                                     "shape_aspect": shape_aspect, "relative_aspect_error": rel_error})
                if rel_error > 0.02:
                    errors.append(f"Picture appears stretched rather than proportionally cropped: {slide['slide_id']}/{name}")
    except ImportError:
        warnings.append("Pillow unavailable; picture aspect could not be audited")
    render_path = vdir / "render" / "render-manifest.json"
    if not render_path.exists():
        errors.append("Real render manifest missing")
        manifest = {}
    else:
        manifest = load_json(render_path)
        if manifest["deck_sha256"] != rec["sha256"]:
            errors.append("Render belongs to an older or different deck hash")
        if manifest["target_software_compatibility"] != "verified":
            warnings.append("Target software/version compatibility is unverified; real LibreOffice render is retained")
        if manifest.get("font_checks", {}).get("missing_fonts"):
            errors.append("Requested fonts unavailable: " + ", ".join(manifest["font_checks"]["missing_fonts"]))
    timing = load_json(vdir / "timing-plan.json") if (vdir / "timing-plan.json").exists() else None
    if timing and sum(x["seconds"] for x in timing["slides"]) != rec["constraints"]["total_seconds"]:
        errors.append("Planning time allocation does not match frozen duration")
    report = {"version": version, "deck_sha256": rec["sha256"], "errors": errors, "warnings": warnings,
              "image_aspect_checks": image_checks,
              "technical_checks_passed": not errors, "semantic_quality_certified": False,
              "visual_review_required": True, "render_target_compatibility": manifest.get("target_software_compatibility", "missing"),
              "checked_at": utcnow()}
    atomic_json(vdir / "audit.json", report)
    print(json.dumps(report, ensure_ascii=False))
    if errors:
        raise PPTXError("Technical audit failed; see audit.json")


def review(args: argparse.Namespace) -> None:
    work = Path(args.work)
    _, state = load_work(work)
    version, rec, vdir = get_version(work, state, args.version)
    review_obj = load_json(args.review)
    if args.reject:
        require_not_final(state, "review --reject")
        rec["accepted"] = False
        rec["review_status"] = "rejected"
        atomic_json(vdir / "review.json", review_obj)
        save_state(work, state)
        print(json.dumps({"version": version, "review_status": "rejected"}))
        return
    audit_obj = load_json(vdir / "audit.json") if (vdir / "audit.json").exists() else None
    if not audit_obj or audit_obj["errors"]:
        raise PPTXError("Acceptance requires a passing technical audit")
    if not review_obj.get("all_pages_viewed") or not review_obj.get("evidence_checked"):
        raise PPTXError("Acceptance requires explicit all-page visual and evidence checks")
    pages = review_obj.get("page_reviews", [])
    actual_inv = load_json(vdir / "inventory.json")
    expected_ids = [s["slide_id"] for s in actual_inv["slides"]]
    reviewed_ids = [p.get("slide_id") for p in pages]
    if (len(pages) != rec["slide_count"] or len(set(reviewed_ids)) != len(reviewed_ids)
            or set(reviewed_ids) != set(expected_ids) or any(p.get("status") != "pass" for p in pages)):
        raise PPTXError("Every actual slide_id must appear exactly once with an individual passing review")
    require_not_final(state, "review")
    rec["accepted"] = True
    rec["review_status"] = "accepted"
    atomic_json(vdir / "review.json", review_obj)
    save_state(work, state)
    print(json.dumps({"version": version, "review_status": "accepted"}))


def rollback(args: argparse.Namespace) -> None:
    work, out = Path(args.work), require_dir(args.output)
    _, state = load_work(work)
    target_id, target_rec, target_dir = get_version(work, state, args.to)
    if not target_rec["accepted"]:
        raise PPTXError("Rollback destination must be a previously accepted version")
    head_id, head_rec, head_dir = get_version(work, state, None)
    if head_id == target_id:
        raise PPTXError("Head already equals rollback destination")
    require_not_final(state, "rollback")
    version = next_version(state)
    vdir = require_dir(version_dir(work, version))
    copy_file(target_dir / "deck.pptx", vdir / "deck.pptx")
    if file_digest(vdir / "deck.pptx") != target_rec["sha256"]:
        raise PPTXError("Rollback copy hash mismatch")
    copy_evidence(target_dir, vdir)
    if (target_dir / "timing-plan.json").exists():
        copy_file(target_dir / "timing-plan.json", vdir / "timing-plan.json")
    after_inv = inventory(vdir / "deck.pptx")
    atomic_json(vdir / "inventory.json", after_inv)
    before_inv = load_json(head_dir / "inventory.json")
    diff = diff_inventories(before_inv, after_inv, [])
    atomic_json(vdir / "diff.json", diff)
    change = {"kind": "rollback", "instruction": args.reason, "instruction_source": "explicit rollback command",
              "base_version": head_id, "base_sha256": head_rec["sha256"], "restored_from": target_id,
              "candidate_version": version, "candidate_sha256": target_rec["sha256"],
              "actual_changed_parts": diff["changed_parts"], "validation": {
                  "restored_hash_matches_accepted_version": True, "diff_recomputed": True,
                  "status": "candidate_pending_fresh_render"}}
    atomic_json(vdir / "change-record.json", change)
    record = {"version": version, "parent": head_id, "kind": "rollback", "restored_from": target_id,
              "created_at": utcnow(), "deck": f"versions/{version}/deck.pptx", "code_sha256": code_hashes(), "sha256": target_rec["sha256"],
              "accepted": False, "review_status": "candidate", "constraints": target_rec["constraints"],
              "slide_count": target_rec["slide_count"]}
    register_version(work, state, version, record)
    copy_file(vdir / "deck.pptx", out / "working.pptx")
    atomic_json(out / "working-version.json", {"version": version, "sha256": target_rec["sha256"], "status": "partial"})
    print(json.dumps({"version": version, "restored_from": target_id, "sha256": target_rec["sha256"]}))


def diff_command(args: argparse.Namespace) -> None:
    before = inventory(args.before)
    after = inventory(args.after)
    diff = diff_inventories(before, after, args.targets or [])
    atomic_json(args.out, diff)
    print(json.dumps({"changed_parts": diff["changed_parts"],
                      "unexpected_non_target_changes": diff["unexpected_non_target_changes"]}))


def finalize(args: argparse.Namespace) -> None:
    work, out = Path(args.work), require_dir(args.output)
    discovery, state = load_work(work)
    version, rec, vdir = get_version(work, state, args.version)
    if state["head"] != version or not rec["accepted"]:
        raise PPTXError("Final must be the unique accepted current head")
    manifest = load_json(vdir / "render" / "render-manifest.json")
    if manifest["deck_sha256"] != rec["sha256"]:
        raise PPTXError("Refusing to deliver stale PDF/PNG from another version")
    rendered_pdf = vdir / "render" / "deck.pdf"
    if not rendered_pdf.is_file() or file_digest(rendered_pdf) != manifest.get("pdf_sha256"):
        raise PPTXError("Actual rendered PDF hash does not match its manifest")
    rendered_pages = sorted((vdir / "render" / "pages").glob("page-*.png"))
    expected_pages = manifest.get("page_png_sha256", {})
    if len(rendered_pages) != rec["slide_count"] or {p.name for p in rendered_pages} != set(expected_pages):
        raise PPTXError("Actual rendered PNG set does not match its manifest")
    for page in rendered_pages:
        if file_digest(page) != expected_pages[page.name]:
            raise PPTXError(f"Actual rendered PNG hash does not match its manifest: {page.name}")
    payload = load_json(args.result_payload) if args.result_payload else None
    contract = load_json(work / "result-contract.json")
    expected = set(contract["result_keys"])
    if payload is not None:
        if set(payload) != expected or payload.get("case_id") != discovery["case_id"]:
            raise PPTXError("result payload must contain exactly the original case_id/output_contract keys")
    else:
        existing_result = out / "result.json"
        if not existing_result.is_file():
            raise PPTXError("finalize requires --result-payload or an existing contract-matching result.json")
        current = load_json(existing_result)
        if set(current) != expected or current.get("case_id") != discovery["case_id"]:
            raise PPTXError("Existing result.json must still contain exactly the original case_id/output_contract keys")
    copy_file(vdir / "deck.pptx", out / "presentation.pptx")
    copy_file(vdir / "render" / "deck.pdf", out / "presentation.pdf")
    require_dir(out / "slides")
    for old in (out / "slides").glob("page-*.png"):
        old.unlink()
    for p in sorted((vdir / "render" / "pages").glob("page-*.png")):
        copy_file(p, out / "slides" / p.name)
    for kind in ("evidence", "notes"):
        dest = out / kind
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(vdir / kind, dest)
    require_dir(out / "diff")
    for vid, vrec in state["versions"].items():
        vd = version_dir(work, vid)
        for name in ("diff.json", "change-record.json", "review.json", "audit.json", "render-diff.json", "restoration-pixel-diff.json", "baseline-to-final-render-diff.json"):
            if (vd / name).exists():
                copy_file(vd / name, out / "diff" / f"{vid}-{name}")
    # Baseline-to-final semantic/page diff is always recomputed at closure.
    baseline_id = min(state["versions"], key=lambda x: int(x[1:]))
    baseline_inv = load_json(version_dir(work, baseline_id) / "inventory.json")
    final_diff = diff_inventories(baseline_inv, inventory(vdir / "deck.pptx"), [])
    atomic_json(out / "diff" / f"{baseline_id}-to-{version}-final.json", final_diff)
    atomic_json(out / "render-report.json", manifest)
    chain = {"head": state["head"], "versions": state["versions"]}
    atomic_json(out / "version-record.json", chain)
    if (vdir / "timing-plan.json").exists():
        copy_file(vdir / "timing-plan.json", out / "timing-plan.json")
    final_pointer = {"final_version": version, "pptx": "presentation.pptx", "pdf": "presentation.pdf",
                     "pptx_sha256": file_digest(out / "presentation.pptx"),
                     "pdf_sha256": file_digest(out / "presentation.pdf"), "accepted": True,
                     "render_deck_sha256": manifest["deck_sha256"], "finalized_at": utcnow()}
    if final_pointer["pptx_sha256"] != rec["sha256"]:
        raise PPTXError("Final PPTX hash differs from accepted version")
    if payload is not None:
        atomic_json(out / "result.json", payload)
    atomic_json(out / "final-version.json", final_pointer)
    state["final"] = version
    save_state(work, state)
    # A closed output has one unambiguous final PPTX/PDF/render set, not a parallel "working" final.
    for draft in (out / "working.pptx", out / "working.pdf", out / "working-version.json"):
        if draft.exists():
            draft.unlink()
    draft_pages = out / "working-pages"
    if draft_pages.is_dir():
        for page in draft_pages.glob("page-*.png"):
            page.unlink()
        if not any(draft_pages.iterdir()):
            draft_pages.rmdir()
    print(json.dumps(final_pointer))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    def add(name, func, **kwargs):
        q = sub.add_parser(name, **kwargs)
        q.set_defaults(func=func)
        return q
    q = add("discover", discover)
    q.add_argument("--input", default="/input"); q.add_argument("--work", default="/app/work"); q.add_argument("--output", default="/app/output")
    q = add("generate", generate)
    q.add_argument("--spec", required=True); q.add_argument("--work", default="/app/work"); q.add_argument("--output", default="/app/output")
    q = add("import-baseline", import_baseline)
    q.add_argument("--deck", required=True); q.add_argument("--spec", required=True); q.add_argument("--work", default="/app/work"); q.add_argument("--output", default="/app/output")
    q = add("apply", apply_patch)
    q.add_argument("--patch", required=True); q.add_argument("--work", default="/app/work"); q.add_argument("--output", default="/app/output")
    q = add("render", render)
    q.add_argument("--version"); q.add_argument("--work", default="/app/work"); q.add_argument("--output", default="/app/output"); q.add_argument("--engine")
    q = add("audit", audit)
    q.add_argument("--version"); q.add_argument("--work", default="/app/work")
    q = add("review", review)
    q.add_argument("--version", required=True); q.add_argument("--review", required=True); q.add_argument("--reject", action="store_true"); q.add_argument("--work", default="/app/work")
    q = add("rollback", rollback)
    q.add_argument("--to", required=True); q.add_argument("--reason", required=True); q.add_argument("--work", default="/app/work"); q.add_argument("--output", default="/app/output")
    q = add("diff", diff_command)
    q.add_argument("--before", required=True); q.add_argument("--after", required=True); q.add_argument("--out", required=True); q.add_argument("--targets", nargs="*")
    q = add("finalize", finalize)
    q.add_argument("--version", required=True); q.add_argument("--work", default="/app/work"); q.add_argument("--output", default="/app/output"); q.add_argument("--result-payload")
    args = p.parse_args()
    try:
        args.func(args)
    except (PPTXError, KeyError, ValueError, FileNotFoundError, json.JSONDecodeError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
