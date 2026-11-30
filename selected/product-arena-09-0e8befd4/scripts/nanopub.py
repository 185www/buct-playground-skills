#!/usr/bin/env python3
"""Evidence-first atomic nanopublication workbench (Python standard library).

The model supplies scientific judgments. This program supplies deterministic source
locations, quote checks, numeric bindings, contract projection and JSON/TriG export.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import decimal
import hashlib
import html
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote as uri_quote

VERSION = "1.2.1-local"
RUN_BUDGET_SECONDS = 840  # 900-second harness budget minus a 60-second final-build reserve.
PREDICATES = {
    "has_value", "compared_with", "no_significant_difference", "increases",
    "decreases", "associated_with", "correlated_with", "causes", "predicts",
    "uses_method", "has_sample_size", "has_p_value", "has_interval",
    "includes", "part_of", "located_in", "interacts_with", "binds_to",
    "inhibits", "activates", "expresses", "precedes", "follows", "treats",
    "diagnoses", "not_reported", "other",
}
SUPPORT_STATES = {"supported", "inferred", "contradicted", "not_reported"}
EVIDENCE_ROLES = {"direct", "context", "conflicting", "row_label", "column_label"}
NUMBER_RE = re.compile(r"(?<![\w.])[-+−]?(?:\d+(?:,\d{3})+|\d*\.\d+|\d+)(?:[eE][+-]?\d+)?%?")
DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)
SOURCE_SUFFIXES = {".pdf", ".xml", ".html", ".htm", ".txt", ".md", ".json", ".csv", ".tsv"}


class WorkbenchError(Exception):
    pass


def norm(value: Any) -> str:
    # NFC repairs canonical decomposition without conflating scientific symbols.
    # NFKC would incorrectly make quotes such as "x²"/"x2" and "20%"/"２０％" interchangeable.
    text = unicodedata.normalize("NFC", str(value or ""))
    return re.sub(r"\s+", " ", text).strip()


def search_norm(value: Any) -> str:
    """Compatibility-fold only retrieval, never stored text or verbatim evidence."""
    return unicodedata.normalize("NFKC", norm(value)).casefold()


def sha_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        if default is not None:
            return copy.deepcopy(default)
        raise WorkbenchError(f"Missing JSON file: {path}")

    def reject_constant(value: str) -> Any:
        raise ValueError(f"non-finite/non-JSON number {value}")

    def parse_float(value: str) -> float:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"non-finite number after JSON parsing (numeric overflow): {value}")
        return number

    try:
        return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant, parse_float=parse_float)
    except (json.JSONDecodeError, UnicodeError, ValueError) as exc:
        raise WorkbenchError(f"Invalid UTF-8 JSON in {path}: {exc}") from exc


def json_text(value: Any) -> str:
    """Serialize strict JSON, never JavaScript NaN/Infinity extensions."""
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        rendered = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    except (ValueError, TypeError) as exc:
        raise WorkbenchError(f"Cannot serialize strict JSON for {path}: {exc}") from exc
    temporary.write_text(rendered, encoding="utf-8")
    os.replace(temporary, path)


def as_list(value: Any, key: str) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict) and isinstance(value.get(key), list):
        return value[key]
    raise WorkbenchError(f"Expected a list or an object containing '{key}': {key}")


def local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def run_command(args: list[str], timeout: int = 120) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(args, text=True, capture_output=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WorkbenchError(f"Command failed to start or timed out: {args[0]}: {exc}") from exc


class DeadlineExceeded(Exception):
    pass


def start_runtime(work: Path) -> None:
    path = work / "runtime.json"
    if not path.exists():
        started = time.time()
        write_json(path, {"started_at_epoch": started, "deadline_at_epoch": started + RUN_BUDGET_SECONDS,
                          "final_reserve_seconds": 60})


def remaining_seconds(work: Path) -> float:
    runtime = read_json(work / "runtime.json", {})
    deadline = runtime.get("deadline_at_epoch") if isinstance(runtime, dict) else None
    if not isinstance(deadline, (int, float)):
        return 300.0
    return max(0.0, float(deadline) - time.time())


def command_timeout(work: Path, requested: int) -> int:
    remaining = remaining_seconds(work) - 5
    if remaining <= 0:
        raise WorkbenchError("Workbench time budget exhausted; preserve partial outputs and run the final build")
    return max(1, min(requested, int(remaining)))


@contextmanager
def time_limit(seconds: float):
    """Interrupt a same-process parser on Unix where possible."""
    if seconds <= 0:
        raise DeadlineExceeded("No parser time remains")
    try:
        previous_handler = signal.getsignal(signal.SIGALRM)
        previous_timer = signal.getitimer(signal.ITIMER_REAL)
        def alarm_handler(signum, frame):
            raise DeadlineExceeded("Parser reached the cumulative workbench deadline")
        signal.signal(signal.SIGALRM, alarm_handler)
        signal.setitimer(signal.ITIMER_REAL, seconds)
    except (AttributeError, OSError, ValueError):
        yield
        return
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)
        if previous_timer[0] > 0:
            signal.setitimer(signal.ITIMER_REAL, *previous_timer)


def discover_task(input_dir: Path, explicit: str | None) -> tuple[str, str]:
    candidates = [Path(explicit)] if explicit else [
        input_dir / "task.md", Path("/app/task.md"), Path("/input/task.md"), Path("task.md")
    ]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8"), str(candidate.resolve())
        except (OSError, UnicodeError):
            continue
    return "", "not_found"


def contract_properties(contract: Any) -> tuple[dict[str, Any], list[str], bool, bool]:
    """Return properties, required keys, additionalProperties and is_json_schema.

    A root local $ref is dereferenced only to shape the early partial seed. Full
    validation still uses the original schema; unresolved references fail there.
    """
    if isinstance(contract, dict) and isinstance(contract.get("$ref"), str) and contract["$ref"].startswith("#/"):
        target: Any = contract
        try:
            for token in contract["$ref"][2:].split("/"):
                token = token.replace("~1", "/").replace("~0", "~")
                target = target[token] if isinstance(target, dict) else target[int(token)]
            if target is not contract:
                props, required, additional, _ = contract_properties(target)
                if "additionalProperties" in contract:
                    additional = contract["additionalProperties"] is not False
                return props, required, additional, True
        except (KeyError, IndexError, ValueError, TypeError):
            pass  # validate_schema reports the unresolved reference explicitly.
    if isinstance(contract, list):
        fields = {str(item): {} for item in contract if isinstance(item, str)}
        return fields, list(fields), True, False
    if not isinstance(contract, dict):
        return {}, [], True, False
    schema_markers = {"$ref", "$defs", "definitions", "allOf", "anyOf", "oneOf", "not", "if", "properties", "required", "additionalProperties"}
    if isinstance(contract.get("properties"), dict) or schema_markers.intersection(contract) or (contract.get("type") == "object" and "required" in contract):
        properties = contract.get("properties", {}) if isinstance(contract.get("properties"), dict) else {}
        required = [str(x) for x in contract.get("required", []) if isinstance(x, str)]
        # For $ref/combinator roots, do not inject fields into a possibly closed target.
        default_additional = bool(properties)
        return properties, required, contract.get("additionalProperties", default_additional) is not False, True
    if isinstance(contract.get("fields"), dict):
        fields = contract["fields"]
        required = [k for k, v in fields.items() if not isinstance(v, dict) or v.get("required", True)]
        return fields, required, True, False
    if isinstance(contract.get("fields"), list):
        fields = {str(x): {} for x in contract["fields"] if isinstance(x, str)}
        return fields, list(fields), True, False
    ignored = {"description", "title", "version", "type", "required", "additionalProperties"}
    fields = {k: v for k, v in contract.items() if k not in ignored}
    return fields, list(fields), True, False


def empty_for_schema(schema: Any) -> Any:
    """Create a non-answer placeholder; never invent enum/zero/false scientific values."""
    if not isinstance(schema, dict):
        return None
    if "const" in schema:
        return copy.deepcopy(schema["const"])
    kind = schema.get("type")
    if isinstance(kind, list) and "null" in kind:
        return None
    if isinstance(kind, list):
        kind = next((x for x in kind if x != "null"), None)
    if kind == "object" or isinstance(schema.get("properties"), dict):
        props, _, _, _ = contract_properties(schema)
        return {key: empty_for_schema(value) for key, value in props.items()}
    if kind == "array":
        return []
    if kind == "string":
        return ""
    return None


def partial_status_for_schema(schema: Any) -> Any:
    if schema is False:
        return None
    if isinstance(schema, dict) and isinstance(schema.get("enum"), list):
        for candidate in ("partial", "failed", "in_progress", "pending"):
            if candidate in schema["enum"]:
                return candidate
        return None
    if isinstance(schema, dict) and schema.get("type") not in (None, "string", ["string", "null"], ["null", "string"]):
        return empty_for_schema(schema)
    return "partial"


def make_seed(case: dict[str, Any], case_id: str) -> dict[str, Any]:
    contract = case.get("output_contract", case.get("outputContract", {}))
    props, _, additional, is_schema = contract_properties(contract)
    seed = {key: empty_for_schema(value) if is_schema else None for key, value in props.items()}
    seed["case_id"] = case_id
    not_started = "No claims have been built yet; source reading is incomplete."
    if "status" in props:
        seed["status"] = partial_status_for_schema(props["status"])
    elif additional:
        seed["status"] = "partial"
    if "sources" in props:
        spec = props["sources"]
        seed["sources"] = [] if not is_schema or spec is True else empty_for_schema(spec)
    elif additional:
        seed["sources"] = []
    for key in ("uncertainties", "uncertainty"):
        if key in props:
            kind = props[key].get("type") if isinstance(props[key], dict) else None
            seed[key] = ([] if kind == "array" else not_started) if is_schema else None
            if key == "uncertainties" and kind == "array":
                seed[key] = [{"code": "not_started", "message": not_started}]
        elif additional and key == "uncertainties":
            seed[key] = [{"code": "not_started", "message": not_started}]
    if "change_records" in props:
        spec = props["change_records"]
        seed["change_records"] = [] if not is_schema or spec is True else empty_for_schema(spec)
    elif additional:
        seed["change_records"] = []
    return seed


def apply_partial_status(result: dict[str, Any], case: dict[str, Any]) -> None:
    contract = case.get("output_contract", case.get("outputContract", {})) if isinstance(case, dict) else {}
    props, _, additional, _ = contract_properties(contract)
    if "status" in props:
        result["status"] = partial_status_for_schema(props["status"])
    elif additional:
        result["status"] = "partial"


def source_files(input_dir: Path) -> list[Path]:
    files: list[Path] = []
    if not input_dir.is_dir():
        return files
    for path in sorted(input_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        if path.name == "case.json" or path.name == "task.md":
            continue
        files.append(path)
    return files


def doi_candidates(text: str) -> list[str]:
    found: list[str] = []
    for match in DOI_RE.finditer(text):
        value = html.unescape(match.group(0)).rstrip(".,;)]}>\"'")
        if value not in found:
            found.append(value)
        if len(found) == 5:
            break
    return found


def new_index(source_id: str, path: Path, kind: str) -> dict[str, Any]:
    return {
        "source_id": source_id, "original_path": str(path.resolve()), "sha256": sha_file(path),
        "kind": kind, "page_count": None, "extraction_status": "pending", "units": [],
        "doi_candidates": [], "warnings": [],
    }


def extract_pdf_poppler(index: dict[str, Any], path: Path, work: Path) -> bool:
    executable = shutil.which("pdftotext")
    if not executable:
        return False
    xhtml_path = work / "text" / f"{index['source_id']}.bbox.xhtml"
    xhtml_path.parent.mkdir(parents=True, exist_ok=True)
    bbox_run = run_command([executable, "-bbox-layout", str(path), str(xhtml_path)], timeout=command_timeout(work, 180))
    if bbox_run.returncode != 0:
        index["warnings"].append("pdftotext -bbox-layout: " + norm(bbox_run.stderr)[:500])
        return False
    try:
        # Poppler can emit illegal XML 1.0 control bytes for decorative glyphs.
        # Remove only those codes; all visible text and coordinates remain unchanged.
        xhtml = xhtml_path.read_text(encoding="utf-8", errors="replace")
        xhtml = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", xhtml)
        root = ET.fromstring(xhtml)
    except (ET.ParseError, OSError) as exc:
        index["warnings"].append(f"Cannot parse bbox XHTML: {exc}")
        return False
    pages = [node for node in root.iter() if local_tag(node.tag) == "page"]
    index["page_count"] = len(pages)
    for page_no, page in enumerate(pages, 1):
        blocks = [node for node in page.iter() if local_tag(node.tag) == "block"]
        for block_no, block in enumerate(blocks, 1):
            lines = [node for node in block.iter() if local_tag(node.tag) == "line"]
            for line_no, line in enumerate(lines, 1):
                words = [node for node in line.iter() if local_tag(node.tag) == "word"]
                text = norm(" ".join("".join(word.itertext()) for word in words))
                if not text:
                    continue
                attrs = line.attrib
                try:
                    bbox = [round(float(attrs[k]), 2) for k in ("xMin", "yMin", "xMax", "yMax")]
                except (KeyError, ValueError):
                    bbox = None
                unit_id = f"{index['source_id']}:p{page_no:04d}:b{block_no:04d}:l{line_no:04d}"
                index["units"].append({
                    "unit_id": unit_id, "pdf_page": page_no, "bbox": bbox, "text": text,
                    "locator": f"pdf_page={page_no};block={block_no};line={line_no}",
                    "text_sha256": sha_text(text), "extraction": "pdf_text_layer",
                })
    return True


def extract_pdf_fitz(index: dict[str, Any], path: Path, work: Path) -> bool:
    try:
        import fitz  # type: ignore
    except ImportError:
        return False
    seconds = min(120.0, remaining_seconds(work) - 5)
    if seconds <= 0:
        index["warnings"].append("PyMuPDF skipped because the cumulative parser deadline was reached")
        return False
    limiter = time_limit(seconds)
    limiter.__enter__()
    try:
        document = fitz.open(path)
        index["page_count"] = len(document)
        for page_no, page in enumerate(document, 1):
            data = page.get_text("dict")
            block_no = 0
            for block in data.get("blocks", []):
                if "lines" not in block:
                    continue
                block_no += 1
                for line_no, line in enumerate(block.get("lines", []), 1):
                    text = norm(" ".join("".join(span.get("text", "") for span in line.get("spans", [])).split()))
                    if not text:
                        continue
                    unit_id = f"{index['source_id']}:p{page_no:04d}:b{block_no:04d}:l{line_no:04d}"
                    index["units"].append({
                        "unit_id": unit_id, "pdf_page": page_no,
                        "bbox": [round(float(x), 2) for x in line.get("bbox", [])] or None,
                        "text": text, "locator": f"pdf_page={page_no};block={block_no};line={line_no}",
                        "text_sha256": sha_text(text), "extraction": "pymupdf_text_layer",
                    })
        document.close()
        return True
    except Exception as exc:  # third-party parser errors vary by version
        index["warnings"].append(f"PyMuPDF extraction failed: {norm(exc)[:500]}")
        return False
    finally:
        try:
            if "document" in locals():
                document.close()
        except Exception:
            pass
        limiter.__exit__(None, None, None)


def finalize_pdf_index(index: dict[str, Any]) -> None:
    pages = index.get("page_count") or 0
    nonempty = {unit["pdf_page"] for unit in index["units"]}
    characters = sum(len(unit["text"]) for unit in index["units"])
    if pages and (len(nonempty) / pages < 0.5 or characters < 40 * pages):
        index["extraction_status"] = "needs_ocr"
        index["warnings"].append("Sparse or absent PDF text layer; render/OCR and visually verify before claiming.")
    elif index["units"]:
        index["extraction_status"] = "text_extracted"
    else:
        index["extraction_status"] = "no_text"
    index["doi_candidates"] = doi_candidates("\n".join(unit["text"] for unit in index["units"]))


def extract_markup(index: dict[str, Any], path: Path) -> None:
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        index["extraction_status"] = "parse_error"
        index["warnings"].append(str(exc))
        return
    wanted = {"article-title", "title", "p", "tr", "table-wrap-foot"}

    def visit(node: ET.Element, locator: str) -> None:
        counts: dict[str, int] = {}
        for child in list(node):
            tag = local_tag(child.tag)
            counts[tag] = counts.get(tag, 0) + 1
            child_locator = f"{locator}/{tag}[{counts[tag]}]"
            if tag in wanted:
                text = norm(" ".join("".join(child.itertext()).split()))
                if text:
                    number = len(index["units"]) + 1
                    unit_id = f"{index['source_id']}:u{number:05d}"
                    index["units"].append({
                        "unit_id": unit_id, "pdf_page": None, "bbox": None, "text": text,
                        "locator": child_locator, "text_sha256": sha_text(text), "extraction": "markup_text",
                    })
                if tag != "title":
                    continue
            visit(child, child_locator)
    visit(root, local_tag(root.tag))
    index["extraction_status"] = "text_extracted" if index["units"] else "no_text"
    index["doi_candidates"] = doi_candidates("\n".join(unit["text"] for unit in index["units"]))


def extract_plain(index: dict[str, Any], path: Path) -> None:
    try:
        if path.suffix.lower() == ".json":
            value = read_json(path)
            lines: list[tuple[str, str]] = []

            def flatten(node: Any, locator: str) -> None:
                if isinstance(node, dict):
                    for key, child in node.items():
                        flatten(child, f"{locator}.{key}")
                elif isinstance(node, list):
                    for number, child in enumerate(node):
                        flatten(child, f"{locator}[{number}]")
                elif isinstance(node, (str, int, float)) and norm(node):
                    lines.append((norm(node), locator))
            flatten(value, "$")
        else:
            lines = [(norm(line), f"line={number}") for number, line in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines(), 1) if norm(line)]
        for line, locator in lines:
            number = len(index["units"]) + 1
            unit_id = f"{index['source_id']}:u{number:05d}"
            index["units"].append({
                "unit_id": unit_id, "pdf_page": None, "bbox": None, "text": line,
                "locator": locator, "text_sha256": sha_text(line), "extraction": "plain_text",
            })
        index["extraction_status"] = "text_extracted" if lines else "no_text"
        index["doi_candidates"] = doi_candidates("\n".join(line for line, _ in lines))
    except (OSError, UnicodeError, WorkbenchError) as exc:
        index["extraction_status"] = "read_error"
        index["warnings"].append(str(exc))


def extract_source(source_id: str, path: Path, work: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()
    kind = "pdf" if suffix == ".pdf" else "markup" if suffix in {".xml", ".html", ".htm"} else "text"
    index = new_index(source_id, path, kind)
    try:
        if kind == "pdf":
            if not extract_pdf_poppler(index, path, work) and not extract_pdf_fitz(index, path, work):
                index["extraction_status"] = "extractor_unavailable_or_failed"
                index["warnings"].append("Install/use the declared PDF text tool; do not invent source text.")
            else:
                finalize_pdf_index(index)
        elif kind == "markup":
            extract_markup(index, path)
        else:
            extract_plain(index, path)
    except (OSError, WorkbenchError) as exc:
        index["extraction_status"] = "read_error"
        index["warnings"].append(str(exc))
    return index


def source_metadata_draft(index: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_id": index["source_id"], "file_path": index["original_path"],
        "sha256": index["sha256"], "title": None, "authors": [], "year": None,
        "version": None, "identifiers": {"doi": None, "pmid": None, "arxiv": None},
        "doi_candidates_unverified": index["doi_candidates"],
        "extraction_status": index["extraction_status"], "metadata_evidence_unit_ids": [],
        "uncertainty": "Bibliographic fields require verification against the supplied source.",
    }


def write_init_failure(work: Path, output: Path, case_id: str, message: str) -> None:
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    result = {"case_id": case_id or "unknown_case", "status": "partial", "sources": [],
              "uncertainties": [{"code": "initialization_failed", "message": message}], "change_records": []}
    write_json(output / "result.json", result)
    write_json(output / "validation.json", {"workbench_version": VERSION, "valid": False,
               "errors": [message], "warnings": [], "claim_count": 0, "coverage_gap_count": 0})
    write_json(output / "run-status.json", {"case_id": case_id, "status": "partial", "sources": [],
               "uncertainties": result["uncertainties"], "change_records": []})
    write_json(work / "initialization-failure.json", {"case_id": case_id, "error": message})


def command_init(args: argparse.Namespace) -> int:
    input_dir = Path(args.input).resolve()
    work, output = Path(args.work).resolve(), Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    start_runtime(work)
    case_path = input_dir / "case.json"
    try:
        if not case_path.is_file():
            raise WorkbenchError(f"Required input is missing: {case_path}")
        case = read_json(case_path)
        if not isinstance(case, dict):
            raise WorkbenchError("case.json must contain an object")
        case_id = str(case.get("case_id") or case.get("id") or "")
        if not case_id:
            raise WorkbenchError("case.json lacks the required case_id")
        contract = case.get("output_contract", case.get("outputContract"))
        if not contract:
            raise WorkbenchError("case.json lacks a non-empty output_contract")
        task_text, task_path = discover_task(input_dir, args.task)
        seed = make_seed(case, case_id)
        if not task_text:
            write_json(work / "case.json", case)
            write_json(output / "result.json", seed)
            write_json(output / "validation.json", {"workbench_version": VERSION, "valid": False,
                       "errors": ["Original task.md was not found; pass --task with its actual path."],
                       "warnings": [], "claim_count": 0, "coverage_gap_count": 0})
            raise WorkbenchError("Original task.md was not found; pass --task with its actual path")
        # Save a non-answer partial deliverable before any source hashing or parsing.
        (work / "task.md").write_text(task_text, encoding="utf-8")
        write_json(work / "case.json", case)
        write_json(work / "result-seed.json", seed)
        if not (output / "result.json").exists():
            write_json(output / "result.json", seed)
        early_result = read_json(output / "result.json", seed)
        write_json(output / "run-status.json", {"case_id": case_id,
                   "status": early_result.get("status") or "partial", "sources": early_result.get("sources") or [],
                   "uncertainties": early_result.get("uncertainties") or [{"code": "not_started", "message": "Source indexing has not completed."}],
                   "change_records": early_result.get("change_records") or []})
        for name, value in (("claims.json", {"claims": []}), ("coverage.json", {"items": []}),
                            ("result-draft.json", seed)):
            path = work / name
            if not path.exists():
                write_json(path, value)
        paths = source_files(input_dir)
        case_fingerprint = sha_text(json.dumps(case, ensure_ascii=False, sort_keys=True))
        source_signature = sha_text(json.dumps([[str(path.resolve()), sha_file(path)] for path in paths]))
        run_fingerprint = sha_text(case_fingerprint + source_signature + sha_text(task_text) + task_path)
        previous = read_json(work / "source-manifest.json", {}) if (work / "source-manifest.json").exists() else {}
        if previous and previous.get("run_fingerprint") != run_fingerprint:
            raise WorkbenchError("Work directory belongs to different case content, task, or input hashes; use fresh empty work/output directories")
        manifest: dict[str, Any] = {
            "workbench_version": VERSION, "case_id": case_id, "task_path": task_path,
            "task_found": True, "input_dir": str(input_dir), "case_fingerprint": case_fingerprint,
            "source_signature": source_signature, "run_fingerprint": run_fingerprint, "sources": [],
        }
        sources_path = work / "sources.json"
        old_sources = as_list(read_json(sources_path, {"sources": []}), "sources") if sources_path.exists() else []
        existing_by_identity: dict[tuple[str, str], dict[str, Any]] = {}
        for old in old_sources:
            if not isinstance(old, dict):
                continue
            old_path = Path(str(old.get("file_path", "")))
            if not old_path.is_absolute():
                old_path = input_dir / old_path
            existing_by_identity[(str(old_path.resolve()), str(old.get("sha256")))] = old
        metadata: list[dict[str, Any]] = []
        for number, path in enumerate(paths, 1):
            source_id = f"d{number:02d}"
            index = extract_source(source_id, path, work)
            write_json(work / "index" / f"{source_id}.json", index)
            identity = (str(path.resolve()), index["sha256"])
            draft = copy.deepcopy(existing_by_identity.get(identity)) or source_metadata_draft(index)
            draft.update({"source_id": source_id, "file_path": str(path.resolve()), "sha256": index["sha256"],
                          "extraction_status": index["extraction_status"],
                          "doi_candidates_unverified": index["doi_candidates"]})
            metadata.append(draft)
            manifest["sources"].append({
                "source_id": source_id, "path": str(path), "sha256": index["sha256"],
                "units": len(index["units"]), "pages": index["page_count"],
                "status": index["extraction_status"], "warnings": index["warnings"],
            })
        write_json(sources_path, {"sources": metadata})
        write_json(work / "source-manifest.json", manifest)
        current_result = read_json(output / "result.json", seed)
        degraded = any(item["status"] in {"needs_ocr", "no_text", "read_error", "parse_error", "extractor_unavailable_or_failed", "partial_ocr"} for item in manifest["sources"])
        if degraded:
            apply_partial_status(current_result, case)
            write_json(output / "result.json", current_result)
        write_json(output / "run-status.json", {
            "case_id": case_id, "status": "partial" if degraded else current_result.get("status") or "partial",
            "sources": metadata,
            "uncertainties": current_result.get("uncertainties") or [{"code": "not_started", "message": "Initialization complete; claims are not built yet."}],
            "change_records": current_result.get("change_records") or [],
        })
    except Exception as exc:
        error_message = str(exc) if isinstance(exc, WorkbenchError) else f"{type(exc).__name__}: {exc}"
        failure_case_id = locals().get("case_id", "unknown_case")
        failure_case = locals().get("case", {})
        if not isinstance(failure_case, dict):
            failure_case = {}
        remove_stale_exports(output)
        if not (output / "result.json").exists():
            write_init_failure(work, output, failure_case_id, error_message)
        else:
            try:
                existing = read_json(output / "result.json", {})
            except Exception:
                existing = {}
            if not isinstance(existing, dict) or not existing:
                existing = {"case_id": failure_case_id, "sources": [], "uncertainties": [], "change_records": []}
            apply_partial_status(existing, failure_case)
            if isinstance(existing.get("uncertainties"), list):
                existing["uncertainties"].append({"code": "initialization_failed", "message": error_message})
            write_json(output / "result.json", existing)
            write_json(output / "validation.json", {"workbench_version": VERSION, "valid": False,
                       "errors": [error_message], "warnings": [], "claim_count": 0, "coverage_gap_count": 0})
            write_json(output / "run-status.json", {"case_id": failure_case_id, "status": "partial",
                       "sources": existing.get("sources", []), "uncertainties": existing.get("uncertainties", []),
                       "change_records": existing.get("change_records", [])})
            write_json(work / "initialization-failure.json", {"case_id": failure_case_id, "error": error_message})
        print(json.dumps({"status": "partial", "error": error_message}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps({
        "status": "initialized", "case_id": case_id, "task_found": True,
        "sources": manifest["sources"], "next": [
            f"Read {work / 'source-manifest.json'}, {work / 'result-seed.json'} and the original task/output_contract.",
            "Create an independent coverage checklist from exact task quotes before extracting claims.",
            f"Use search/show/context with --work {work}; keep returned evidence sets small.",
        ],
    }, ensure_ascii=False, indent=2))
    return 0


def load_index(work: Path, source_id: str) -> dict[str, Any]:
    index = read_json(work / "index" / f"{source_id}.json")
    if not isinstance(index, dict) or not isinstance(index.get("units"), list):
        raise WorkbenchError(f"Invalid source index: {source_id}")
    return index


def print_units(units: Iterable[dict[str, Any]]) -> None:
    for unit in units:
        page = unit.get("pdf_page")
        location = f"page={page};bbox={unit.get('bbox')}" if page is not None else unit.get("locator")
        print(f"{unit['unit_id']} | {location} | {unit['text']}")


def command_search(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    source_ids = [args.source] if args.source else [p.stem for p in sorted((work / "index").glob("d*.json"))]
    remaining = args.limit
    printed: set[str] = set()
    for source_id in source_ids:
        index = load_index(work, source_id)
        units = index["units"]
        for number, unit in enumerate(units):
            haystack = search_norm(unit["text"])
            try:
                matched = re.search(args.query, norm(unit["text"]), re.I) is not None if args.regex else search_norm(args.query) in haystack
            except re.error as exc:
                raise WorkbenchError(f"Invalid regular expression: {exc}") from exc
            if not matched:
                continue
            lo, hi = max(0, number - args.context), min(len(units), number + args.context + 1)
            fresh = [item for item in units[lo:hi] if item["unit_id"] not in printed]
            print_units(fresh)
            printed.update(item["unit_id"] for item in fresh)
            remaining -= 1
            if remaining <= 0:
                return 0
    if remaining == args.limit:
        print("NO_MATCH — refine a short literal term; absence from this search does not prove absence from the paper.")
    return 0


def command_show(args: argparse.Namespace) -> int:
    index = load_index(Path(args.work).resolve(), args.source)
    units = [u for u in index["units"] if args.page is None or u.get("pdf_page") == args.page]
    if args.locator:
        units = [u for u in units if args.locator.casefold() in str(u.get("locator", "")).casefold()]
    print_units(units[:args.max_lines])
    if len(units) > args.max_lines:
        print(f"TRUNCATED: {len(units) - args.max_lines} further units; use search/context rather than expanding the whole source.")
    return 0


def command_context(args: argparse.Namespace) -> int:
    source_id = args.unit.split(":", 1)[0]
    index = load_index(Path(args.work).resolve(), source_id)
    units = index["units"]
    positions = [i for i, unit in enumerate(units) if unit["unit_id"] == args.unit]
    if not positions:
        raise WorkbenchError(f"Unknown unit_id: {args.unit}")
    position = positions[0]
    print_units(units[max(0, position - args.before):min(len(units), position + args.after + 1)])
    return 0


def page_range(value: str) -> list[int]:
    pages: set[int] = set()
    for part in value.split(","):
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", part.strip())
        if not match:
            raise WorkbenchError("Pages must be comma-separated positive integers or ranges, e.g. 1,3-5")
        start, end = int(match.group(1)), int(match.group(2) or match.group(1))
        if start < 1 or end < start or end - start > 20:
            raise WorkbenchError("A single OCR/render request is limited to at most 21 ordered pages")
        pages.update(range(start, end + 1))
    if len(pages) > 21:
        raise WorkbenchError("A single OCR/render request is limited to 21 total pages")
    return sorted(pages)


def command_render(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    index = load_index(work, args.source)
    source = Path(index["original_path"])
    target_dir = work / "renders"
    target_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[str] = []
    for page in page_range(str(args.page)):
        target = target_dir / f"{args.source}-page-{page:04d}.png"
        executable = shutil.which("pdftoppm")
        if executable:
            prefix = str(target.with_suffix(""))
            result = run_command([executable, "-f", str(page), "-l", str(page), "-singlefile", "-r", str(args.dpi), "-png", str(source), prefix], timeout=command_timeout(work, 120))
            if result.returncode != 0:
                raise WorkbenchError(norm(result.stderr)[:800])
        else:
            try:
                import fitz  # type: ignore
                with time_limit(min(120.0, remaining_seconds(work) - 5)):
                    document = fitz.open(source)
                    document[page - 1].get_pixmap(dpi=args.dpi).save(target)
                    document.close()
            except Exception as exc:
                raise WorkbenchError(f"No usable PDF renderer: {exc}") from exc
        if not target.is_file():
            raise WorkbenchError(f"Renderer did not create {target}")
        outputs.append(str(target))
    print(json.dumps({"rendered": outputs, "note": "Inspect the actual image; use it to verify symbols, table row/column labels and broken text-layer operators."}, indent=2))
    return 0


def command_ocr(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    index_path = work / "index" / f"{args.source}.json"
    index = load_index(work, args.source)
    tesseract = shutil.which("tesseract")
    if not tesseract:
        raise WorkbenchError("No tesseract executable. Use the task-declared OCR tool or report OCR_unavailable; do not invent text.")
    pages = page_range(args.pages)
    for page in pages:
        render_args = argparse.Namespace(work=args.work, source=args.source, page=str(page), dpi=args.dpi)
        if command_render(render_args) != 0:
            raise WorkbenchError(f"Could not render page {page}")
        image = work / "renders" / f"{args.source}-page-{page:04d}.png"
        result = run_command([tesseract, str(image), "stdout", "-l", args.language], timeout=command_timeout(work, 120))
        if result.returncode != 0:
            raise WorkbenchError("OCR failed: " + norm(result.stderr)[:800])
        # Preserve any usable text-layer units; replace only earlier OCR units for this page.
        index["units"] = [u for u in index["units"] if not (u.get("pdf_page") == page and u.get("extraction") == "ocr_requires_visual_verification")]
        for line_no, line in enumerate(result.stdout.splitlines(), 1):
            text = norm(line)
            if not text:
                continue
            unit_id = f"{args.source}:p{page:04d}:ocr:l{line_no:04d}"
            index["units"].append({
                "unit_id": unit_id, "pdf_page": page, "bbox": None, "text": text,
                "locator": f"pdf_page={page};ocr_line={line_no}", "text_sha256": sha_text(text),
                "extraction": "ocr_requires_visual_verification",
            })
        index["units"].sort(key=lambda u: (u.get("pdf_page") or 0, u["unit_id"]))
        index["extraction_status"] = "partial_ocr"
        index["warnings"].append(f"OCR page {page}; every quoted OCR symbol must be checked against the rendered image.")
        write_json(index_path, index)
    sources_path = work / "sources.json"
    sources_document = read_json(sources_path, {"sources": []})
    for source in as_list(sources_document, "sources"):
        if isinstance(source, dict) and source.get("source_id") == args.source:
            source["extraction_status"] = index["extraction_status"]
    write_json(sources_path, sources_document)
    manifest_path = work / "source-manifest.json"
    manifest = read_json(manifest_path, {})
    for source in manifest.get("sources", []) if isinstance(manifest, dict) else []:
        if source.get("source_id") == args.source:
            source["status"] = index["extraction_status"]
            source["units"] = len(index["units"])
            source["warnings"] = index["warnings"]
    write_json(manifest_path, manifest)
    print(f"OCR units added for {args.source}, pages {pages}; original text-layer units preserved; visual verification remains required.")
    return 0


def canonical_number(value: Any) -> str:
    text = str(value).strip().replace(",", "")
    if text.startswith("−"):
        text = "-" + text[1:]
    percent = text.endswith("%")
    if percent:
        text = text[:-1]
    try:
        number = decimal.Decimal(text)
        rendered = format(number.normalize(), "f")
        if "." in rendered:
            rendered = rendered.rstrip("0").rstrip(".")
        return rendered + ("%" if percent else "")
    except decimal.InvalidOperation:
        return norm(text)


NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}


def number_word_value(text: Any) -> str | None:
    """Parse explicit English integer number words; no approximate or decimal guessing."""
    words = norm(text).lower().replace("-", " ").split()
    percent = bool(words and words[-1] == "percent")
    if percent:
        words = words[:-1]
    words = [word for word in words if word != "and"]
    if not words:
        return None
    total, current = 0, 0
    for word in words:
        if word in NUMBER_WORDS:
            current += NUMBER_WORDS[word]
        elif word == "hundred":
            if current == 0:
                return None
            current *= 100
        elif word in {"thousand", "million"}:
            if current == 0:
                return None
            total += current * (1000 if word == "thousand" else 1000000)
            current = 0
        else:
            return None
    return str(total + current) + ("%" if percent else "")


def numbers_in(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for child in value.values():
            found |= numbers_in(child)
    elif isinstance(value, list):
        for child in value:
            found |= numbers_in(child)
    elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
        for match in NUMBER_RE.finditer(str(value)):
            found.add(canonical_number(match.group(0)))
    return found


def union_bbox(units: list[dict[str, Any]]) -> list[float] | None:
    boxes = [u.get("bbox") for u in units if isinstance(u.get("bbox"), list) and len(u["bbox"]) == 4]
    if len(boxes) != len(units) or not boxes:
        return None
    if len({u.get("pdf_page") for u in units}) != 1:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def resolve_claim(claim: dict[str, Any], work: Path, errors: list[str]) -> dict[str, Any]:
    resolved = copy.deepcopy(claim)
    claim_id = str(claim.get("id") or "UNKNOWN")
    resolved_evidence: list[dict[str, Any]] = []
    seen_evidence_ids: set[str] = set()
    for position, evidence in enumerate(claim.get("evidence") or [], 1):
        prefix = f"{claim_id}.evidence[{position - 1}]"
        if not isinstance(evidence, dict):
            errors.append(f"{prefix}: must be an object")
            continue
        evidence_id = str(evidence.get("evidence_id") or f"E{position}")
        if evidence_id in seen_evidence_ids:
            errors.append(f"{prefix}: duplicate evidence_id {evidence_id}")
        seen_evidence_ids.add(evidence_id)
        source_id, unit_ids, quote = evidence.get("source_id"), evidence.get("unit_ids"), evidence.get("quote")
        if not isinstance(source_id, str) or not isinstance(unit_ids, list) or not unit_ids or not all(isinstance(x, str) for x in unit_ids) or not isinstance(quote, str) or not norm(quote):
            errors.append(f"{prefix}: source_id, non-empty string unit_ids and exact non-empty quote are required")
            continue
        if len(set(unit_ids)) != len(unit_ids):
            errors.append(f"{prefix}: unit_ids must not contain duplicates")
            continue
        try:
            index = load_index(work, source_id)
        except WorkbenchError as exc:
            errors.append(f"{prefix}: {exc}")
            continue
        by_id = {unit["unit_id"]: unit for unit in index["units"]}
        missing = [unit_id for unit_id in unit_ids if unit_id not in by_id]
        if missing:
            errors.append(f"{prefix}: unknown unit_ids {missing}")
            continue
        positions_by_id = {unit["unit_id"]: number for number, unit in enumerate(index["units"])}
        selected_positions = [positions_by_id[unit_id] for unit_id in unit_ids]
        if selected_positions != list(range(selected_positions[0], selected_positions[0] + len(selected_positions))):
            errors.append(f"{prefix}: unit_ids must be unique, consecutive and in source order; use separate evidence items for noncontiguous support")
            continue
        units = [by_id[unit_id] for unit_id in unit_ids]
        combined = "\n".join(unit["text"] for unit in units)
        if norm(quote) not in norm(combined):
            errors.append(f"{prefix}: quote is not a case-sensitive, whitespace-normalized contiguous substring of the selected units")
            continue
        if len(units) > 1:
            reduced_sets = [units[1:], units[:-1]]
            if any(norm(quote) in norm("\n".join(unit["text"] for unit in reduced)) for reduced in reduced_sets):
                errors.append(f"{prefix}: selected units include an unnecessary endpoint; reduce to the shortest sufficient contiguous sequence")
                continue
        pages = sorted({unit["pdf_page"] for unit in units if unit.get("pdf_page") is not None})
        record = {
            "evidence_id": evidence_id, "role": evidence.get("role", "direct"),
            "source_id": source_id, "source_sha256": index["sha256"],
            "text": quote, "normalized_text": norm(quote), "text_sha256": sha_text(norm(quote)),
            "unit_ids": unit_ids, "pdf_page": pages[0] if len(pages) == 1 else None, "pdf_pages": pages,
            "bbox": union_bbox(units),
            "locations": [{"unit_id": u["unit_id"], "pdf_page": u.get("pdf_page"), "bbox": u.get("bbox"),
                           "locator": u.get("locator"), "text_sha256": u.get("text_sha256"),
                           "extraction": u.get("extraction")} for u in units],
        }
        if any(u.get("extraction") == "ocr_requires_visual_verification" for u in units):
            record["visual_verification_required"] = True
            record["visually_verified"] = evidence.get("visually_verified") is True
            if evidence.get("visually_verified") is not True:
                errors.append(f"{prefix}: OCR evidence requires visually_verified=true after inspecting the rendered page")
        resolved_evidence.append(record)
    resolved["evidence"] = resolved_evidence
    return resolved


def validate_claim(claim: dict[str, Any], original: dict[str, Any], errors: list[str], warnings: list[str]) -> None:
    claim_id = str(claim.get("id") or "UNKNOWN")
    required = ["id", "statement", "subject", "predicate", "object", "support_status", "evidence", "confidence", "semantic_review"]
    for key in required:
        if key not in original:
            errors.append(f"{claim_id}: missing required field {key}")
    if not isinstance(claim.get("statement"), str) or not norm(claim.get("statement")):
        errors.append(f"{claim_id}: statement must be a non-empty string")
    if claim.get("predicate") not in PREDICATES:
        errors.append(f"{claim_id}: predicate must use the controlled vocabulary or 'other'")
    if claim.get("predicate") == "other" and (
            not isinstance(claim.get("predicate_verbatim"), str) or not norm(claim.get("predicate_verbatim"))):
        errors.append(f"{claim_id}: predicate_verbatim must be a non-empty string when predicate=other")
    state = claim.get("support_status")
    if state not in SUPPORT_STATES:
        errors.append(f"{claim_id}: invalid support_status {state!r}")
    if state == "not_reported":
        if not norm(claim.get("absence_scope")) or not isinstance(claim.get("search_trail"), list) or not claim.get("search_trail"):
            errors.append(f"{claim_id}: not_reported requires absence_scope and a non-empty search_trail")
    elif not claim.get("evidence"):
        errors.append(f"{claim_id}: supported/inferred/contradicted claims require resolved evidence")
    # Check role/state consistency without turning previously optional fields into
    # new mandatory inputs. resolve_claim retains the first-round E1/direct defaults.
    roles = {item.get("role") for item in claim.get("evidence") or [] if isinstance(item, dict)}
    if state == "supported" and "direct" not in roles:
        errors.append(f"{claim_id}: supported claims require at least one evidence item with role=direct")
    if state == "contradicted" and "conflicting" not in roles:
        errors.append(f"{claim_id}: contradicted claims require explicit role=conflicting evidence")
    review = original.get("semantic_review")
    if not isinstance(review, dict):
        errors.append(f"{claim_id}: semantic_review object is mandatory")
    else:
        for key in ("atomic", "scope_preserved", "direction_checked", "negation_checked"):
            if review.get(key) is not True:
                errors.append(f"{claim_id}: semantic_review.{key} must be true")
        expected_support = False if state in {"contradicted", "not_reported"} else True
        if review.get("evidence_supports") is not expected_support:
            errors.append(f"{claim_id}: semantic_review.evidence_supports must be {str(expected_support).lower()} for support_status={state}")
    scientific_payload = {key: original.get(key) for key in ("statement", "subject", "object", "qualifiers") if key in original}
    claim_numbers = numbers_in(scientific_payload)
    if isinstance(review, dict):
        if claim_numbers and review.get("numeric_context_checked") is not True:
            errors.append(f"{claim_id}: numeric claims require semantic_review.numeric_context_checked=true")
        if not claim_numbers and review.get("numeric_context_checked") is False:
            errors.append(f"{claim_id}: numeric_context_checked cannot be false for a nonnumeric claim")
    evidence = claim.get("evidence") or []
    by_evidence = {e.get("evidence_id"): e for e in evidence}
    if len(by_evidence) != len(evidence):
        errors.append(f"{claim_id}: evidence IDs must be unique")
    for item in evidence:
        if item.get("role") not in EVIDENCE_ROLES:
            errors.append(f"{claim_id}.{item.get('evidence_id')}: invalid evidence role")
        if len(item.get("unit_ids", [])) > 4:
            warnings.append(f"{claim_id}.{item.get('evidence_id')}: evidence spans >4 lines; shorten only if the remaining quote stays sufficient")
        if len(item.get("normalized_text", "")) > 700:
            warnings.append(f"{claim_id}.{item.get('evidence_id')}: quote >700 characters; test whether a smaller sufficient fragment exists")
    bindings = original.get("numeric_bindings", [])
    if not isinstance(bindings, list):
        errors.append(f"{claim_id}: numeric_bindings must be a list")
        bindings = []
    bound_numbers: set[str] = set()
    for position, binding in enumerate(bindings):
        prefix = f"{claim_id}.numeric_bindings[{position}]"
        if not isinstance(binding, dict) or "value" not in binding:
            errors.append(f"{prefix}: object with value is required")
            continue
        number = canonical_number(binding["value"])
        bound_numbers.add(number)
        kind = binding.get("kind", "prose")
        if kind not in {"prose", "table_cell", "figure", "derived"}:
            errors.append(f"{prefix}: invalid numeric binding kind {kind!r}")
        item = by_evidence.get(binding.get("evidence_id"))
        if not item:
            errors.append(f"{prefix}: evidence_id does not reference this claim's evidence")
        source_text = binding.get("source_text")
        if item and source_text is not None:
            if not isinstance(source_text, str) or norm(source_text) not in norm(item.get("normalized_text", "")):
                errors.append(f"{prefix}: source_text is not an exact fragment of the cited evidence")
            elif number_word_value(source_text) != number:
                errors.append(f"{prefix}: source_text does not evaluate to the normalized numeric value")
        if item and kind != "derived" and number not in numbers_in(item.get("normalized_text", "")) and source_text is None:
            errors.append(f"{prefix}: value {binding['value']} is not present in the cited evidence fragment; spelled-out integers require source_text")
        if kind == "derived":
            inputs, operation = binding.get("inputs"), binding.get("operation")
            if state != "inferred":
                errors.append(f"{prefix}: derived values require support_status=inferred")
            if not isinstance(inputs, list) or not inputs or not isinstance(operation, str):
                errors.append(f"{prefix}: derived values require numeric inputs and an operation")
            else:
                try:
                    values = [decimal.Decimal(canonical_number(x).rstrip("%")) for x in inputs]
                    if operation == "ratio" and len(values) == 2 and values[1] != 0:
                        computed = values[0] / values[1]
                    elif operation in {"difference", "percentage_point_difference"} and len(values) == 2:
                        computed = values[0] - values[1]
                    elif operation == "sum":
                        computed = sum(values, decimal.Decimal(0))
                    elif operation == "mean":
                        computed = sum(values, decimal.Decimal(0)) / len(values)
                    elif operation == "product":
                        computed = decimal.Decimal(1)
                        for value in values:
                            computed *= value
                    else:
                        raise WorkbenchError("unsupported operation or operands")
                    if canonical_number(computed) != number:
                        errors.append(f"{prefix}: declared operation gives {canonical_number(computed)}, not {number}")
                    available = set().union(*(numbers_in(e.get("normalized_text", "")) for e in evidence)) if evidence else set()
                    missing_inputs = {canonical_number(x) for x in inputs} - available
                    if missing_inputs:
                        errors.append(f"{prefix}: derived inputs not found in claim evidence: {sorted(missing_inputs)}")
                except (decimal.InvalidOperation, WorkbenchError, ZeroDivisionError) as exc:
                    errors.append(f"{prefix}: invalid derived calculation: {exc}")
        has_table_labels = kind == "table_cell" or binding.get("row") is not None or binding.get("column") is not None
        if kind == "table_cell" and binding.get("row") is None and binding.get("column") is None:
            errors.append(f"{prefix}: table_cell requires at least one applicable row or column binding")
        if kind == "table_cell" and item and item.get("role") != "direct":
            errors.append(f"{prefix}: table value evidence must have role=direct")
        context_quote = binding.get("context_quote")
        if has_table_labels:
            if not isinstance(context_quote, str) or not norm(context_quote):
                errors.append(f"{prefix}: table values require context_quote isolating the labelled cell")
            elif item:
                normalized_context = norm(context_quote)
                if normalized_context not in norm(item.get("normalized_text", "")):
                    errors.append(f"{prefix}: context_quote is not contained in the value evidence")
                context_numbers = numbers_in(normalized_context)
                if number not in context_numbers:
                    errors.append(f"{prefix}: value {binding['value']} is absent from context_quote")
                if context_numbers != {number}:
                    errors.append(f"{prefix}: table context_quote must contain only this cell's numeric value, not a whole multi-value row")
                labels = [norm(binding.get(side)) for side in ("row", "column") if binding.get(side) is not None]
                if labels and not any(label and label in normalized_context for label in labels):
                    errors.append(f"{prefix}: context_quote must contain the row or column label adjacent to the isolated value")
        for side in ("row", "column"):
            label = binding.get(side)
            evidence_id = binding.get(f"{side}_evidence_id")
            if label is not None:
                label_item = by_evidence.get(evidence_id)
                if not label_item:
                    errors.append(f"{prefix}: {side} requires a valid {side}_evidence_id")
                else:
                    expected_role = f"{side}_label"
                    if label_item.get("role") != expected_role:
                        errors.append(f"{prefix}: {side}_evidence_id must reference role={expected_role}")
                    if norm(label) not in norm(label_item.get("normalized_text", "")):
                        errors.append(f"{prefix}: {side} label {label!r} is absent from its label evidence")
    missing = claim_numbers - bound_numbers
    if missing:
        errors.append(f"{claim_id}: unbound numeric values in scientific content: {sorted(missing)}")
    confidence = original.get("confidence")
    if not isinstance(confidence, dict) or confidence.get("level") not in {"high", "moderate", "low"} or not norm(confidence.get("basis")):
        errors.append(f"{claim_id}: confidence requires level=high|moderate|low and a concrete basis")
    elif confidence.get("level") == "high" and state != "supported":
        errors.append(f"{claim_id}: high confidence is reserved for directly supported claims")
    if isinstance(original.get("statement"), str) and re.search(r"\b(?:and|whereas|while)\b|;", original["statement"], re.I):
        warnings.append(f"{claim_id}: conjunction/semicolon detected; atomic=true is accepted only if only one independently testable relation remains")


def resolve_placeholders(value: Any, context: dict[str, Any], errors: list[str] | None = None, path: str = "result") -> Any:
    """Resolve references without discarding unrelated valid draft fields."""
    if isinstance(value, dict) and set(value) == {"$use"}:
        key = value["$use"]
        if key not in context:
            message = f"{path}: unknown $use reference {key!r}"
            if errors is None:
                raise WorkbenchError(message)
            errors.append(message)
            return None
        return copy.deepcopy(context[key])
    if isinstance(value, dict) and set(value) == {"$use", "field"}:
        claim_id, field = value["$use"], value["field"]
        for claim in context["claims"]:
            if claim.get("id") == claim_id:
                if field in claim:
                    return copy.deepcopy(claim[field])
                break
        message = f"{path}: unknown claim/field reference {claim_id!r}.{field!r}"
        if errors is None:
            raise WorkbenchError(message)
        errors.append(message)
        return None
    if isinstance(value, dict) and "$use" in value:
        message = f"{path}: malformed $use placeholder; use exactly {{'$use': name}} or {{'$use': claim_id, 'field': field}} as the entire object"
        if errors is None:
            raise WorkbenchError(message)
        errors.append(message)
        # Keep the malformed object inspectable while failing this build closed.
        return {key: resolve_placeholders(child, context, errors, f"{path}.{key}") for key, child in value.items()}
    if isinstance(value, dict):
        return {key: resolve_placeholders(child, context, errors, f"{path}.{key}") for key, child in value.items()}
    if isinstance(value, list):
        return [resolve_placeholders(child, context, errors, f"{path}[{number}]") for number, child in enumerate(value)]
    return value


def json_equal(left: Any, right: Any) -> bool:
    """JSON value equality: booleans are not numbers, while 1 and 1.0 are equal."""
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        try:
            return decimal.Decimal(str(left)) == decimal.Decimal(str(right))
        except decimal.InvalidOperation:
            return False
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(json_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(json_equal(left[key], right[key]) for key in left)
    if left is None or right is None:
        return left is None and right is None
    return isinstance(left, str) and isinstance(right, str) and left == right


def validate_schema(value: Any, schema: Any, path: str, errors: list[str], root: Any = None,
                    ref_stack: set[tuple[int, str]] | None = None) -> None:
    """Bounded JSON Schema subset; unsupported structural rules fail closed."""
    if schema is True:
        return
    if schema is False:
        errors.append(f"{path}: schema false rejects every value")
        return
    if not isinstance(schema, dict):
        errors.append(f"{path}: invalid schema node")
        return
    root = schema if root is None else root
    ref_stack = set() if ref_stack is None else ref_stack
    if "$ref" in schema:
        reference = schema["$ref"]
        marker = (id(value), str(reference))
        if not isinstance(reference, str) or not reference.startswith("#/"):
            errors.append(f"{path}: only local JSON-pointer $ref is supported")
            return
        if marker in ref_stack:
            errors.append(f"{path}: circular $ref without descending into a value")
            return
        target = root
        try:
            for token in reference[2:].split("/"):
                token = token.replace("~1", "/").replace("~0", "~")
                target = target[token] if isinstance(target, dict) else target[int(token)]
        except (KeyError, IndexError, ValueError, TypeError):
            errors.append(f"{path}: unresolved $ref {reference}")
            return
        validate_schema(value, target, path, errors, root, ref_stack | {marker})
    for key in ("if", "then", "else", "not", "dependentSchemas", "dependencies", "patternProperties", "propertyNames",
                "additionalItems", "unevaluatedProperties", "unevaluatedItems", "contentEncoding", "contentSchema"):
        if key in schema:
            errors.append(f"{path}: unsupported output_contract keyword {key}; manual contract review required")
    if "allOf" in schema:
        for child in schema["allOf"]:
            validate_schema(value, child, path, errors, root, ref_stack)
    if "anyOf" in schema:
        branches: list[list[str]] = []
        for child in schema["anyOf"]:
            branch_errors: list[str] = []
            validate_schema(value, child, path, branch_errors, root, ref_stack)
            branches.append(branch_errors)
        if not branches or all(branches):
            errors.append(f"{path}: no anyOf branch matches")
    if "oneOf" in schema:
        matches = 0
        for child in schema["oneOf"]:
            branch_errors = []
            validate_schema(value, child, path, branch_errors, root, ref_stack)
            matches += not branch_errors
        if matches != 1:
            errors.append(f"{path}: oneOf requires exactly one match, found {matches}")
    if "const" in schema and not json_equal(value, schema["const"]):
        errors.append(f"{path}: does not match const")
    if isinstance(schema.get("enum"), list) and not any(json_equal(value, option) for option in schema["enum"]):
        errors.append(f"{path}: value is outside enum")
    kind = schema.get("type")
    kinds = kind if isinstance(kind, list) else [kind] if kind else []
    checks = {
        "object": lambda x: isinstance(x, dict), "array": lambda x: isinstance(x, list),
        "string": lambda x: isinstance(x, str), "boolean": lambda x: isinstance(x, bool),
        "number": lambda x: isinstance(x, (int, float)) and not isinstance(x, bool),
        # JSON Schema integer is mathematical: an integral finite float is valid.
        "integer": lambda x: ((isinstance(x, int) and not isinstance(x, bool))
                              or (isinstance(x, float) and x.is_integer())),
        "null": lambda x: x is None,
    }
    unknown_types = [item for item in kinds if item not in checks]
    if unknown_types:
        errors.append(f"{path}: unknown schema type(s) {unknown_types}")
        return
    if kinds and not any(checks[item](value) for item in kinds):
        errors.append(f"{path}: expected type {kinds}")
        return
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: shorter than minLength")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: longer than maxLength")
        if "pattern" in schema:
            try:
                if re.search(schema["pattern"], value) is None:
                    errors.append(f"{path}: does not match pattern")
            except (re.error, TypeError):
                errors.append(f"{path}: invalid schema pattern")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        for key, operator in (("minimum", lambda a, b: a < b), ("maximum", lambda a, b: a > b),
                              ("exclusiveMinimum", lambda a, b: a <= b), ("exclusiveMaximum", lambda a, b: a >= b)):
            if key in schema and operator(value, schema[key]):
                errors.append(f"{path}: violates {key}")
        if "multipleOf" in schema:
            try:
                divisor = decimal.Decimal(str(schema["multipleOf"]))
                if divisor <= 0:
                    raise decimal.InvalidOperation
                if decimal.Decimal(str(value)) % divisor != 0:
                    errors.append(f"{path}: violates multipleOf")
            except (decimal.InvalidOperation, ValueError):
                errors.append(f"{path}: invalid multipleOf schema")
    if isinstance(value, dict):
        props = schema.get("properties", {}) if isinstance(schema.get("properties"), dict) else {}
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key}: required field is absent")
        for trigger, dependencies in schema.get("dependentRequired", {}).items() if isinstance(schema.get("dependentRequired", {}), dict) else []:
            if trigger in value:
                for dependency in dependencies if isinstance(dependencies, list) else []:
                    if dependency not in value:
                        errors.append(f"{path}.{dependency}: required by dependentRequired when {trigger} is present")
        if "minProperties" in schema and len(value) < schema["minProperties"]:
            errors.append(f"{path}: violates minProperties")
        if "maxProperties" in schema and len(value) > schema["maxProperties"]:
            errors.append(f"{path}: violates maxProperties")
        additional = schema.get("additionalProperties", True)
        for key in value:
            if key not in props:
                if path == "result" and key == "case_id":
                    continue  # Harbor requires case_id even if a closed schema omitted it.
                if additional is False:
                    errors.append(f"{path}.{key}: additional property forbidden by output_contract")
                elif isinstance(additional, (dict, bool)):
                    validate_schema(value[key], additional, f"{path}.{key}", errors, root, ref_stack)
        for key, child_schema in props.items():
            if key in value:
                validate_schema(value[key], child_schema, f"{path}.{key}", errors, root, ref_stack)
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: violates minItems")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: violates maxItems")
        if schema.get("uniqueItems") is True:
            if any(json_equal(value[i], value[j]) for i in range(len(value)) for j in range(i + 1, len(value))):
                errors.append(f"{path}: violates uniqueItems")
        prefix = schema.get("prefixItems", [])
        if isinstance(prefix, list):
            for number, child_schema in enumerate(prefix):
                if number < len(value):
                    validate_schema(value[number], child_schema, f"{path}[{number}]", errors, root, ref_stack)
        if "items" in schema:
            start = len(prefix) if isinstance(prefix, list) and prefix else 0
            for number, child in enumerate(value[start:], start):
                validate_schema(child, schema["items"], f"{path}[{number}]", errors, root, ref_stack)
        if "contains" in schema:
            matches = 0
            for number, child in enumerate(value):
                branch_errors = []
                validate_schema(child, schema["contains"], f"{path}[{number}]", branch_errors, root, ref_stack)
                matches += not branch_errors
            minimum = schema.get("minContains", 1)
            maximum = schema.get("maxContains")
            if matches < minimum:
                errors.append(f"{path}: contains match count {matches} is below minContains {minimum}")
            if maximum is not None and matches > maximum:
                errors.append(f"{path}: contains match count {matches} exceeds maxContains {maximum}")


def validate_contract(result: dict[str, Any], case: dict[str, Any], errors: list[str]) -> None:
    contract = case.get("output_contract", case.get("outputContract"))
    if not contract:
        errors.append("result: original non-empty output_contract is unavailable")
        return
    props, required, additional, is_schema = contract_properties(contract)
    if is_schema:
        validate_schema(result, contract, "result", errors)
    else:
        for key in required:
            if key not in result:
                errors.append(f"result.{key}: original output_contract field is absent")
                continue
            spec = props.get(key)
            kind = spec.get("type") if isinstance(spec, dict) else None
            allows_null = (
                isinstance(spec, str) and spec.lower() == "null"
            ) or (
                isinstance(spec, dict) and (
                    kind == "null" or isinstance(kind, list) and "null" in kind
                    or "const" in spec and spec.get("const") is None
                    or isinstance(spec.get("enum"), list) and any(option is None for option in spec["enum"])
                )
            )
            # Plain field mappings do not define collection non-emptiness. In
            # particular, empty conflicts/gaps/answers can be legitimate; coverage
            # and explicit schema constraints, not a field-name heuristic, govern completeness.
            if result[key] is None and not allows_null or result[key] == "":
                errors.append(f"result.{key}: original output_contract field is empty")
                continue
            if isinstance(spec, str) and spec.lower() in {"object", "array", "string", "boolean", "number", "integer", "null"}:
                validate_schema(result[key], {"type": spec.lower()}, f"result.{key}", errors)
            elif isinstance(spec, dict) and ("type" in spec or "properties" in spec or "enum" in spec):
                validate_schema(result[key], spec, f"result.{key}", errors)
    if "case_id" not in result or not norm(result.get("case_id")):
        errors.append("result.case_id: required")


def validate_coverage(coverage: Any, task_text: str, claims: list[dict[str, Any]], errors: list[str]) -> list[dict[str, Any]]:
    if not task_text:
        errors.append("coverage: original task text is unavailable; coverage cannot be validated")
    items = as_list(coverage, "items")
    if not items:
        errors.append("coverage: independent checklist is empty")
        return []
    claim_ids = {claim.get("id") for claim in claims}
    gaps: list[dict[str, Any]] = []
    seen: set[str] = set()
    for position, item in enumerate(items):
        prefix = f"coverage.items[{position}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix}: must be an object")
            continue
        required_id, quote = item.get("required_id"), item.get("task_quote")
        if not norm(required_id) or required_id in seen:
            errors.append(f"{prefix}: required_id must be non-empty and unique")
        seen.add(str(required_id))
        if not isinstance(quote, str) or not norm(quote) or not task_text or norm(quote) not in norm(task_text):
            errors.append(f"{prefix}: task_quote must be an exact case-sensitive whitespace-normalized fragment of the original task")
        state = item.get("status")
        if state == "covered":
            linked = item.get("claim_ids")
            if not isinstance(linked, list) or not linked:
                errors.append(f"{prefix}: covered item requires claim_ids")
            else:
                unknown = [claim_id for claim_id in linked if claim_id not in claim_ids]
                if unknown:
                    errors.append(f"{prefix}: unknown claim_ids {unknown}")
        elif state == "gap":
            if not norm(item.get("reason")):
                errors.append(f"{prefix}: gap requires a concrete reason")
            gaps.append({"required_id": required_id, "task_quote": quote, "reason": item.get("reason")})
        else:
            errors.append(f"{prefix}: status must be covered or gap")
    return gaps


def rdf_literal(value: Any) -> str:
    """RDF/Turtle-compatible quoted literal with strict escaping of all controls."""
    text = value if isinstance(value, str) else json_text(value)
    return json_text(text)


def rdf_json_literal(value: Any) -> str:
    return rdf_literal(json_text(value))


def rdf_component(value: Any) -> str:
    # Percent encoding avoids collisions such as C/1 versus C:1 after sanitization.
    return uri_quote(str(value), safe="")


def semantic_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "number" if isinstance(value, (int, float)) else type(value).__name__


def export_trig(case_id: str, claims: list[dict[str, Any]], sources: list[dict[str, Any]]) -> str:
    """Export unsigned local nanopublications with four linked named graphs each.

    Deterministic local URNs are not Trusty URIs or claims of server publication.
    JSON literals retain structured values for which no external entity URI has
    been verified; scientific interpretation remains in the resolved JSON record.
    """
    safe_case = rdf_component(case_id)
    source_by_id = {source.get("source_id"): source for source in sources}
    lines = [
        "@prefix np: <http://www.nanopub.org/nschema#> .",
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
        "@prefix dcterms: <http://purl.org/dc/terms/> .",
        "@prefix prov: <http://www.w3.org/ns/prov#> .",
        "@prefix ex: <https://example.org/nanopub-evidence#> .", "",
    ]
    for claim in claims:
        claim_id = rdf_component(claim.get("id"))
        base = f"urn:nanopub-evidence:{safe_case}:{claim_id}"
        head = f"{base}:Head"
        assertion = f"{base}:assertion"
        provenance = f"{base}:provenance"
        pubinfo = f"{base}:publication-info"
        statement = f"{base}:statement"
        subject = f"{base}:subject"
        obj = f"{base}:object"
        predicate_code = str(claim.get("predicate"))
        predicate = f"https://example.org/nanopub-evidence/predicate/{rdf_component(predicate_code)}"
        lines += [f"<{head}> {{", f"  <{base}> a np:Nanopublication ;",
                  f"    np:hasAssertion <{assertion}> ;",
                  f"    np:hasProvenance <{provenance}> ;",
                  f"    np:hasPublicationInfo <{pubinfo}> .", "}", ""]
        lines += [f"<{assertion}> {{",
                  # A real RDF relation plus reification; the predicate is an IRI, not a literal.
                  f"  <{subject}> <{predicate}> <{obj}> .",
                  f"  <{statement}> a rdf:Statement, ex:AtomicClaim ;",
                  f"    rdf:subject <{subject}> ;",
                  f"    rdf:predicate <{predicate}> ;",
                  f"    rdf:object <{obj}> ;",
                  f"    dcterms:description {rdf_literal(claim.get('statement'))} ;",
                  f"    ex:subjectJson {rdf_json_literal(claim.get('subject'))} ;",
                  f"    ex:objectJson {rdf_json_literal(claim.get('object'))} ;",
                  f"    ex:qualifiersJson {rdf_json_literal(claim.get('qualifiers', {}))} ;",
                  f"    ex:numericBindingsJson {rdf_json_literal(claim.get('numeric_bindings', []))} ;",
                  f"    ex:semanticReviewJson {rdf_json_literal(claim.get('semantic_review', {}))} .",
                  f"  <{subject}> ex:json {rdf_json_literal(claim.get('subject'))} ;",
                  f"    ex:semanticType {rdf_literal(semantic_type(claim.get('subject')))} .",
                  f"  <{obj}> ex:json {rdf_json_literal(claim.get('object'))} ;",
                  f"    ex:semanticType {rdf_literal(semantic_type(claim.get('object')))} .",
                  f"  <{predicate}> ex:predicateCode {rdf_literal(predicate_code)} ."]
        if claim.get("predicate_verbatim"):
            lines.append(f"  <{statement}> ex:predicateVerbatim {rdf_literal(claim.get('predicate_verbatim'))} .")
        lines += ["}", ""]
        lines.append(f"<{provenance}> {{")
        for evidence in claim.get("evidence", []):
            evidence_id = rdf_component(evidence.get("evidence_id"))
            evidence_uri = f"{base}:evidence:{evidence_id}"
            source_id = str(evidence.get("source_id"))
            source_uri = f"urn:nanopub-evidence-source:{rdf_component(source_id)}"
            lines += [f"  <{assertion}> prov:wasDerivedFrom <{evidence_uri}> .",
                      f"  <{evidence_uri}> a prov:Entity, ex:EvidenceFragment ;",
                      f"    prov:value {rdf_literal(evidence.get('normalized_text'))} ;",
                      f"    dcterms:identifier {rdf_literal(evidence.get('text_sha256'))} ;",
                      f"    prov:wasDerivedFrom <{source_uri}> ;",
                      f"    ex:sourceId {rdf_literal(source_id)} ;",
                      f"    ex:sourceSha256 {rdf_literal(evidence.get('source_sha256'))} ;",
                      f"    ex:evidenceRole {rdf_literal(evidence.get('role'))} ;",
                      f"    ex:unitIds {rdf_json_literal(evidence.get('unit_ids'))} ;",
                      f"    ex:pdfPages {rdf_json_literal(evidence.get('pdf_pages', []))} ;",
                      f"    ex:bbox {rdf_json_literal(evidence.get('bbox'))} ;",
                      f"    ex:locations {rdf_json_literal(evidence.get('locations'))} ."]
        if claim.get("support_status") == "not_reported":
            # Contextual evidence never replaces the actual scoped-search activity.
            search = f"{base}:absence-search"
            lines += [f"  <{assertion}> prov:wasGeneratedBy <{search}> .",
                      f"  <{search}> a ex:ScopedAbsenceSearch ;",
                      f"    ex:absenceScope {rdf_literal(claim.get('absence_scope'))} ;",
                      f"    ex:searchTrail {rdf_json_literal(claim.get('search_trail', []))} ."]
        lines += ["}", ""]
        lines += [f"<{pubinfo}> {{",
                  f"  <{base}> a ex:EvidenceNanopublication ;",
                  f"    ex:supportStatus {rdf_literal(claim.get('support_status'))} ;",
                  f"    ex:confidence {rdf_json_literal(claim.get('confidence'))} ;",
                  f"    ex:workbenchVersion {rdf_literal(VERSION)} ."]
        source_ids = sorted({str(e.get("source_id")) for e in claim.get("evidence", [])})
        for source_id in source_ids:
            source = source_by_id.get(source_id, {})
            source_uri = f"urn:nanopub-evidence-source:{rdf_component(source_id)}"
            lines.append(f"  <{base}> prov:wasDerivedFrom <{source_uri}> .")
            lines.append(f"  <{source_uri}> a prov:Entity, ex:ScientificSource ;")
            lines.append(f"    ex:sha256 {rdf_literal(source.get('sha256'))} .")
            if source.get("title") not in (None, ""):
                lines.append(f"  <{source_uri}> dcterms:title {rdf_literal(source.get('title'))} .")
            authors = source.get("authors", [])
            for author in authors:
                lines.append(f"  <{source_uri}> dcterms:creator {rdf_literal(author)} .")
            # RDF graph order is not semantic; the JSON array retains source author order.
            lines.append(f"  <{source_uri}> ex:authorsJson {rdf_json_literal(authors)} .")
            if source.get("year") not in (None, ""):
                lines.append(f"  <{source_uri}> dcterms:issued {rdf_literal(str(source.get('year')))} .")
            if source.get("version") not in (None, ""):
                lines.append(f"  <{source_uri}> ex:sourceVersion {rdf_literal(source.get('version'))} .")
            identifiers = source.get("identifiers", {})
            if isinstance(identifiers, dict):
                for key, identifier in identifiers.items():
                    if identifier not in (None, ""):
                        lines.append(f"  <{source_uri}> dcterms:identifier {rdf_literal(str(identifier))} .")
                        lines.append(f"  <{source_uri}> ex:{rdf_component(key)} {rdf_literal(str(identifier))} .")
                lines.append(f"  <{source_uri}> ex:identifiersJson {rdf_json_literal(identifiers)} .")
            if source.get("uncertainty"):
                lines.append(f"  <{source_uri}> ex:sourceUncertainty {rdf_literal(source.get('uncertainty'))} .")
        lines += ["}", ""]
    return "\n".join(lines)


def validate_sources(sources: list[Any], work: Path, errors: list[str], warnings: list[str]) -> bool:
    """Validate file identity and bibliographic evidence; return whether extraction is degraded."""
    manifest = read_json(work / "source-manifest.json", {})
    input_dir = Path(manifest.get("input_dir", "/input"))
    degraded = False
    seen: set[str] = set()
    for position, source in enumerate(sources):
        prefix = f"sources[{position}]"
        if not isinstance(source, dict):
            errors.append(f"{prefix}: source metadata must be an object")
            continue
        source_id = str(source.get("source_id") or "")
        if not source_id or source_id in seen:
            errors.append(f"{prefix}: source_id must be non-empty and unique")
            continue
        seen.add(source_id)
        try:
            index = load_index(work, source_id)
        except WorkbenchError as exc:
            errors.append(f"{prefix}: {exc}")
            continue
        if source.get("sha256") != index.get("sha256"):
            errors.append(f"{prefix}: source SHA-256 does not match the initialized source")
        path = Path(str(source.get("file_path") or ""))
        if not path.is_absolute():
            path = input_dir / path
        try:
            resolved_path = path.resolve()
        except OSError:
            resolved_path = path
        if str(resolved_path) != index.get("original_path"):
            errors.append(f"{prefix}: file_path does not match the initialized source")
        if not resolved_path.is_file():
            errors.append(f"{prefix}: original source file is unavailable at {resolved_path}")
            degraded = True
        elif sha_file(resolved_path) != index.get("sha256"):
            errors.append(f"{prefix}: source changed after initialization; use fresh work/output directories")
            degraded = True
        status = index.get("extraction_status")
        if source.get("extraction_status") != status:
            errors.append(f"{prefix}: extraction_status is stale; expected {status!r}")
        if status in {"needs_ocr", "no_text", "read_error", "parse_error", "extractor_unavailable_or_failed", "partial_ocr"}:
            degraded = True
            warnings.append(f"{prefix}: source extraction status is {status}; affected completeness requires explicit review")
        unit_ids = source.get("metadata_evidence_unit_ids", [])
        if not isinstance(unit_ids, list) or not all(isinstance(item, str) for item in unit_ids):
            errors.append(f"{prefix}: metadata_evidence_unit_ids must be a string array")
            continue
        by_id = {unit["unit_id"]: unit for unit in index["units"]}
        unknown = [item for item in unit_ids if item not in by_id]
        if unknown:
            errors.append(f"{prefix}: unknown metadata evidence unit IDs {unknown}")
        metadata_text = norm("\n".join(by_id[item]["text"] for item in unit_ids if item in by_id))
        title, authors, year = source.get("title"), source.get("authors", []), source.get("year")
        identifiers = source.get("identifiers", {})
        has_metadata = bool(title or authors or year or source.get("version") or any(identifiers.values()) if isinstance(identifiers, dict) else True)
        if has_metadata and not unit_ids:
            errors.append(f"{prefix}: non-null bibliographic metadata requires metadata_evidence_unit_ids")
        if title:
            if not isinstance(title, str) or norm(title) not in metadata_text:
                errors.append(f"{prefix}: title is not present in the cited metadata evidence")
        else:
            warnings.append(f"{prefix}: bibliographic field title is unverified/not reported")
        if not isinstance(authors, list) or not all(isinstance(author, str) for author in authors):
            errors.append(f"{prefix}: authors must be a string array")
        else:
            for author in authors:
                if norm(author) not in metadata_text:
                    errors.append(f"{prefix}: author {author!r} is not present in the cited metadata evidence")
        if year is not None and year != "":
            if norm(year) not in metadata_text:
                errors.append(f"{prefix}: year is not present in the cited metadata evidence")
        else:
            warnings.append(f"{prefix}: bibliographic field year is unverified/not reported")
        version = source.get("version")
        if version not in (None, "") and (not isinstance(version, str) or norm(version) not in metadata_text):
            errors.append(f"{prefix}: version is not present verbatim in the cited metadata evidence")
        if not isinstance(identifiers, dict):
            errors.append(f"{prefix}: identifiers must be an object")
        else:
            for key, identifier in identifiers.items():
                if identifier not in (None, "") and norm(identifier) not in metadata_text:
                    errors.append(f"{prefix}: identifier {key}={identifier!r} is not present in the cited metadata evidence")
    expected_ids = {str(item.get("source_id")) for item in manifest.get("sources", []) if isinstance(item, dict)}
    missing_sources = expected_ids - seen
    unexpected_sources = seen - expected_ids
    if missing_sources:
        errors.append(f"sources: initialized input sources are missing from metadata: {sorted(missing_sources)}")
    if unexpected_sources:
        errors.append(f"sources: metadata contains sources absent from the initialized input: {sorted(unexpected_sources)}")
    return degraded


def remove_stale_exports(output: Path) -> None:
    for name in ("nanopublications.json", "nanopublications.trig"):
        path = output / name
        if path.is_file():
            path.unlink()


def command_build_inner(args: argparse.Namespace) -> int:
    work, output = Path(args.work).resolve(), Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    warnings: list[str] = []
    case = read_json(work / "case.json")
    if not isinstance(case, dict):
        raise WorkbenchError("Initialized case.json must contain an object")
    case_id = str(case.get("case_id") or case.get("id") or "")
    if not case_id:
        raise WorkbenchError("Initialized case.json lacks case_id")
    manifest = read_json(work / "source-manifest.json")
    if manifest.get("case_id") != case_id or not manifest.get("task_found"):
        raise WorkbenchError("Source manifest case identity/task availability does not match the initialized case")
    original_claims = as_list(read_json(work / "claims.json"), "claims")
    claims: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for position, original in enumerate(original_claims):
        if not isinstance(original, dict):
            errors.append(f"claims[{position}]: must be an object")
            continue
        claim_id = str(original.get("id") or f"claims[{position}]")
        if claim_id in seen_ids:
            errors.append(f"{claim_id}: duplicate claim ID")
        seen_ids.add(claim_id)
        resolved = resolve_claim(original, work, errors)
        validate_claim(resolved, original, errors, warnings)
        claims.append(resolved)
    sources = as_list(read_json(work / "sources.json"), "sources")
    source_by_id = {source.get("source_id"): source for source in sources if isinstance(source, dict)}
    for claim in claims:
        for evidence in claim.get("evidence", []):
            if evidence.get("source_id") not in source_by_id:
                errors.append(f"{claim.get('id')}: source metadata missing for {evidence.get('source_id')}")
    task_text = (work / "task.md").read_text(encoding="utf-8") if (work / "task.md").exists() else ""
    gaps = validate_coverage(read_json(work / "coverage.json"), task_text, claims, errors)
    uncertainties = [{"claim_id": claim.get("id"), "support_status": claim.get("support_status"),
                      "reason": claim.get("uncertainty") or claim.get("absence_scope") or "Evidence is indirect, conflicting or absent."}
                     for claim in claims if claim.get("support_status") != "supported"]
    uncertainties += gaps
    degraded_source = validate_sources(sources, work, errors, warnings)
    draft = read_json(work / "result-draft.json", make_seed(case, case_id))
    validation = {"workbench_version": VERSION, "valid": not errors, "errors": errors, "warnings": warnings,
                  "claim_count": len(claims), "coverage_gap_count": len(gaps), "checked_at": dt.datetime.now(dt.timezone.utc).isoformat()}
    status = "partial" if errors or gaps or degraded_source or any(c.get("support_status") != "supported" for c in claims) else "success"
    if not claims:
        status = "partial"
    contract = case.get("output_contract", case.get("outputContract", {}))
    contract_props, _, additional, _ = contract_properties(contract)
    reported_status = status if status == "success" else partial_status_for_schema(contract_props["status"]) if "status" in contract_props else status
    changes_path = work / "change-records.json"
    changes = read_json(changes_path, [])
    record = {"sequence": len(changes) + 1, "timestamp": validation["checked_at"], "action": "build",
              "claims_sha256": sha_text(json.dumps(claims, ensure_ascii=False, sort_keys=True)),
              "status": status, "error_count": len(errors), "warning_count": len(warnings)}
    changes.append(record)
    context = {"claims": claims, "sources": sources, "uncertainties": uncertainties, "change_records": changes,
               "validation": validation, "status": reported_status, "case_id": case_id, "gaps": gaps}
    result = resolve_placeholders(draft, context, errors)
    if not isinstance(result, dict):
        errors.append("result-draft.json must resolve to an object")
        result = make_seed(case, case_id)
    result["case_id"] = case_id
    for claim_field in ("claims", "nanopublications", "assertions"):
        if claim_field in result and result[claim_field] in (None, []):
            result[claim_field] = copy.deepcopy(claims)
    for key, value in (("status", reported_status), ("sources", sources), ("uncertainties", uncertainties),
                       ("change_records", changes), ("validation", validation)):
        if key in result and (result[key] in (None, "", [], {}) or key == "status" and status == "partial"):
            result[key] = copy.deepcopy(value)
        elif key not in result and additional:
            result[key] = copy.deepcopy(value)
    base_errors = list(errors)
    preliminary_contract_errors: list[str] = []
    validate_contract(result, case, preliminary_contract_errors)
    if base_errors or preliminary_contract_errors:
        status = "partial"
        reported_status = partial_status_for_schema(contract_props["status"]) if "status" in contract_props else status
        apply_partial_status(result, case)
    validation["valid"] = not base_errors and not preliminary_contract_errors
    validation["errors"] = base_errors + preliminary_contract_errors
    record["status"] = result.get("status") or status
    record["error_count"] = len(validation["errors"])
    record["warning_count"] = len(warnings)
    if isinstance(result.get("change_records"), list):
        result["change_records"] = copy.deepcopy(changes)
    if isinstance(result.get("validation"), dict):
        result["validation"] = copy.deepcopy(validation)
    final_contract_errors: list[str] = []
    validate_contract(result, case, final_contract_errors)
    errors = base_errors + final_contract_errors
    validation["valid"] = not errors
    validation["errors"] = errors
    record["error_count"] = len(errors)
    if isinstance(result.get("change_records"), list):
        result["change_records"] = copy.deepcopy(changes)
    if isinstance(result.get("validation"), dict):
        result["validation"] = copy.deepcopy(validation)
    write_json(output / "validation.json", validation)
    write_json(output / "result.json", result)
    write_json(output / "run-status.json", {"case_id": case_id, "status": status,
               "sources": sources, "uncertainties": uncertainties, "change_records": changes})
    write_json(changes_path, changes)
    if not errors:
        publications = {"case_id": case_id, "claims": claims, "sources": sources}
        trig = export_trig(case_id, claims, sources)
        write_json(output / "nanopublications.json", publications)
        (output / "nanopublications.trig").write_text(trig, encoding="utf-8")
        write_json(work / "last-good-result.json", result)
        write_json(work / "last-good-nanopublications.json", publications)
        (work / "last-good-nanopublications.trig").write_text(trig, encoding="utf-8")
    else:
        remove_stale_exports(output)
    print(json.dumps(validation, ensure_ascii=False, indent=2))
    return 0 if not errors else 2


def persist_build_failure(args: argparse.Namespace, exc: Exception) -> int:
    """Best-effort failure writer that never leaves stale successful exports."""
    work, output = Path(args.work).resolve(), Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    message = f"{type(exc).__name__}: {exc}"
    try:
        case = read_json(work / "case.json", {})
    except Exception:
        case = {}
    case_id = str(case.get("case_id") or case.get("id") or "unknown_case") if isinstance(case, dict) else "unknown_case"
    result: dict[str, Any] = {}
    for candidate in (output / "result.json", work / "last-good-result.json"): 
        try:
            loaded = read_json(candidate)
            if isinstance(loaded, dict):
                result = loaded
                break
        except Exception:
            continue
    if not result:
        result = make_seed(case, case_id) if isinstance(case, dict) else {"case_id": case_id}
    result["case_id"] = case_id
    contract = case.get("output_contract", case.get("outputContract", {})) if isinstance(case, dict) else {}
    _, _, additional, _ = contract_properties(contract)
    apply_partial_status(result, case if isinstance(case, dict) else {})
    validation = {"workbench_version": VERSION, "valid": False, "errors": [message], "warnings": [],
                  "claim_count": None, "coverage_gap_count": None,
                  "checked_at": dt.datetime.now(dt.timezone.utc).isoformat()}
    if isinstance(result.get("validation"), dict) or "validation" not in result and additional:
        result["validation"] = copy.deepcopy(validation)
    failure_uncertainty = {"code": "build_failed", "message": message}
    if isinstance(result.get("uncertainties"), list):
        result["uncertainties"].append(failure_uncertainty)
    elif "uncertainties" not in result and additional:
        result["uncertainties"] = [failure_uncertainty]
    changes_path = work / "change-records.json"
    try:
        changes = read_json(changes_path, [])
        if not isinstance(changes, list):
            changes = []
    except Exception:
        changes = []
    changes.append({"sequence": len(changes) + 1, "timestamp": validation["checked_at"],
                    "action": "build_failed", "status": "partial", "error": message})
    if isinstance(result.get("change_records"), list) or "change_records" not in result and additional:
        result["change_records"] = copy.deepcopy(changes)
    remove_stale_exports(output)
    write_json(output / "validation.json", validation)
    write_json(output / "result.json", result)
    write_json(output / "run-status.json", {"case_id": case_id, "status": "partial",
               "sources": result.get("sources", []), "uncertainties": result.get("uncertainties", [failure_uncertainty]),
               "change_records": changes})
    write_json(changes_path, changes)
    print(json.dumps(validation, ensure_ascii=False, indent=2))
    return 2


def command_build(args: argparse.Namespace) -> int:
    try:
        if remaining_seconds(Path(args.work).resolve()) <= 0:
            raise WorkbenchError("Cumulative workbench deadline reached; preserving the best honest partial result")
        return command_build_inner(args)
    except Exception as exc:
        return persist_build_failure(args, exc)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--version", action="version", version=VERSION)
    commands = root.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Index actual case materials and save an early contract-shaped partial result")
    init.add_argument("--input", default="/input")
    init.add_argument("--work", default="/app/work")
    init.add_argument("--output", default="/app/output")
    init.add_argument("--task")
    init.set_defaults(func=command_init)
    search = commands.add_parser("search", help="Search bounded literal terms (or explicit regex) in indexed source lines")
    search.add_argument("--work", default="/app/work")
    search.add_argument("--source")
    search.add_argument("--query", required=True)
    search.add_argument("--regex", action="store_true")
    search.add_argument("--limit", type=int, default=6)
    search.add_argument("--context", type=int, default=0)
    search.set_defaults(func=command_search)
    show = commands.add_parser("show", help="Show one source page or locator subset")
    show.add_argument("--work", default="/app/work")
    show.add_argument("--source", required=True)
    show.add_argument("--page", type=int)
    show.add_argument("--locator")
    show.add_argument("--max-lines", type=int, default=100)
    show.set_defaults(func=command_show)
    context = commands.add_parser("context", help="Show a small neighborhood around one unit")
    context.add_argument("--work", default="/app/work")
    context.add_argument("--unit", required=True)
    context.add_argument("--before", type=int, default=2)
    context.add_argument("--after", type=int, default=2)
    context.set_defaults(func=command_context)
    render = commands.add_parser("render", help="Render selected PDF pages for symbol/table verification")
    render.add_argument("--work", default="/app/work")
    render.add_argument("--source", required=True)
    render.add_argument("--page", required=True, help="Page or comma-separated pages/ranges")
    render.add_argument("--dpi", type=int, default=180)
    render.set_defaults(func=command_render)
    ocr = commands.add_parser("ocr", help="OCR selected pages only when tesseract is available; visual verification stays mandatory")
    ocr.add_argument("--work", default="/app/work")
    ocr.add_argument("--source", required=True)
    ocr.add_argument("--pages", required=True)
    ocr.add_argument("--dpi", type=int, default=220)
    ocr.add_argument("--language", default="eng")
    ocr.set_defaults(func=command_ocr)
    build = commands.add_parser("build", help="Resolve evidence, audit semantics/numerics/coverage/contract, write result and TriG")
    build.add_argument("--work", default="/app/work")
    build.add_argument("--output", default="/app/output")
    build.set_defaults(func=command_build)
    return root


def main() -> int:
    args = parser().parse_args()
    try:
        return args.func(args)
    except WorkbenchError as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
