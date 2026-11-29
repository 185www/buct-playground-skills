#!/usr/bin/env python3
"""Deterministic evidence workbench for Methods/Experiments writing.

This tool indexes and checks supplied materials. It does not decide which
experimental value is scientifically correct or execute a reported workflow.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from time import monotonic
from typing import Any, Iterable
from xml.etree import ElementTree as ET

TOOL_VERSION = "1.3.0"
MAX_TEXT_BYTES = 30 * 1024 * 1024
MAX_INPUT_FILES = 2000
INIT_BUDGET_SECONDS = 120
PDF_TIMEOUT_SECONDS = 45
TEXT_EXTENSIONS = {
    ".txt", ".md", ".rst", ".json", ".jsonl", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".conf", ".py", ".sh", ".bash", ".r",
    ".java", ".c", ".cc", ".cpp", ".h", ".hpp", ".js", ".ts",
    ".csv", ".tsv", ".xml", ".html", ".htm", ".tex", ".bib",
    ".log", ".out", ".err", ".sql", ".properties", ".env",
}
CATEGORY_GROUPS = {
    "steps": {"step"},
    "experimental_settings": {"setting"},
    "parameters": {"parameter"},
    "datasets_splits": {"dataset"},
    "controls_comparisons": {"control"},
    "reproducibility_limitations": {"reproducibility", "limitation"},
}
PARAMETER_HINTS = re.compile(
    r"(?i)(seed|epoch|batch|learning[ _-]?rate|\blr\b|optimizer|weight[ _-]?decay|"
    r"momentum|dropout|temperature|concentration|pressure|voltage|current|"
    r"sample[ _-]?size|split|train|valid(?:ation)?|test|repeat|replicate|"
    r"version|gpu|cpu|memory|workers?|threads?|resolution|threshold|"
    r"hidden[ _-]?(?:dim|size)|layers?|steps?|iterations?|fold|duration|"
    r"rate|time|size|dim|ratio|alpha|beta|gamma|lambda)"
)
KEY_VALUE = re.compile(
    r"^\s*[\"']?(?P<key>--?[A-Za-z][A-Za-z0-9_.-]*|[A-Za-z][A-Za-z0-9_. -]{0,70}?)"
    r"[\"']?\s*[:=]\s*(?P<value>[^,;\]}#]+?)\s*[,;]?\s*$"
)
CLI_VALUE = re.compile(
    r"(?P<key>--?[A-Za-z][A-Za-z0-9_.-]*)\s+(?P<value>[^\s,;]+)"
)
NUMBER = re.compile(r"(?<![A-Za-z0-9_])[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
EMPTY = (None, "", [], {})


class WorkbenchError(Exception):
    """An actionable input or execution error."""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return copy.deepcopy(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise WorkbenchError(f"Cannot read JSON {path}: {exc}") from exc


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise WorkbenchError(f"Cannot read JSONL {path}: {exc}") from exc
    for line_number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise WorkbenchError(f"Invalid JSON in {path}, line {line_number}: {exc.msg}") from exc
        if not isinstance(record, dict):
            raise WorkbenchError(f"Expected an object in {path}, line {line_number}")
        records.append(record)
    return records


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def decode_text(data: bytes) -> tuple[str, bool]:
    try:
        return data.decode("utf-8-sig"), False
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace"), True


def docx_paragraph_text(paragraph: ET.Element) -> str:
    pieces: list[str] = []
    for node in paragraph.iter():
        if node.tag.endswith("}t") and node.text:
            pieces.append(node.text)
        elif node.tag.endswith("}tab"):
            pieces.append("\t")
        elif node.tag.endswith("}br"):
            pieces.append("\n")
    return "".join(pieces).strip()


def extract_docx(source: Path) -> str:
    """Extract body text while retaining generated table row/cell identities."""
    try:
        with zipfile.ZipFile(source) as archive:
            xml = archive.read("word/document.xml")
        root = ET.fromstring(xml)
    except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise WorkbenchError(f"DOCX extraction failed for {source}: {exc}") from exc

    lines: list[str] = []
    table_count = 0

    def extract_table(table: ET.Element, table_number: int) -> None:
        rows = [child for child in table if child.tag.endswith("}tr")]
        for row_number, row in enumerate(rows, 1):
            cells = [child for child in row if child.tag.endswith("}tc")]
            values: list[str] = []
            for cell in cells:
                paragraphs = [
                    docx_paragraph_text(node) for node in cell.iter()
                    if node.tag.endswith("}p")
                ]
                values.append(" ".join(text for text in paragraphs if text))
            if not any(values):
                continue
            labelled_cells = [
                f"Cell {cell_number}: {value}"
                for cell_number, value in enumerate(values, 1)
            ]
            lines.append(
                f"Table {table_number} Row {row_number} | " + " | ".join(labelled_cells)
            )

    def walk_blocks(parent: ET.Element) -> None:
        nonlocal table_count
        for child in parent:
            if child.tag.endswith("}p"):
                text = docx_paragraph_text(child)
                if text:
                    lines.append(text)
            elif child.tag.endswith("}tbl"):
                table_count += 1
                extract_table(child, table_count)
            else:
                # Content controls and other transparent containers retain order.
                walk_blocks(child)

    body = next((node for node in root.iter() if node.tag.endswith("}body")), None)
    walk_blocks(body if body is not None else root)
    return "\n".join(lines) + ("\n" if lines else "")


def extract_ipynb(source: Path) -> str:
    notebook = read_json(source)
    if not isinstance(notebook, dict) or not isinstance(notebook.get("cells"), list):
        raise WorkbenchError(f"Not a valid notebook: {source}")
    blocks: list[str] = []
    for index, cell in enumerate(notebook["cells"], 1):
        if not isinstance(cell, dict):
            continue
        kind = str(cell.get("cell_type", "unknown"))
        blocks.append(f"[cell {index}: {kind}]")
        source_text = cell.get("source", [])
        if isinstance(source_text, str):
            blocks.append(source_text)
        elif isinstance(source_text, list):
            blocks.append("".join(str(item) for item in source_text))
        for output in cell.get("outputs", []) if isinstance(cell.get("outputs"), list) else []:
            if not isinstance(output, dict):
                continue
            text = output.get("text")
            if isinstance(text, list):
                blocks.append("[output]\n" + "".join(str(item) for item in text))
            elif isinstance(text, str):
                blocks.append("[output]\n" + text)
            data = output.get("data")
            if isinstance(data, dict) and "text/plain" in data:
                plain = data["text/plain"]
                blocks.append("[output text/plain]\n" + ("".join(str(item) for item in plain) if isinstance(plain, list) else str(plain)))
    return "\n".join(blocks) + "\n"


def catalog_text_path(work: Path, entry: dict[str, Any]) -> Path:
    relative = entry.get("text_path")
    if not isinstance(relative, str) or not relative:
        raise WorkbenchError(f"Source {entry.get('source_id')} has no extracted text")
    path = (work / relative).resolve()
    if work.resolve() not in path.parents:
        raise WorkbenchError(f"Unsafe extracted-text path in catalog: {relative}")
    return path


def source_text(work: Path, entry: dict[str, Any]) -> str:
    try:
        return catalog_text_path(work, entry).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise WorkbenchError(f"Cannot read extracted source {entry.get('source_id')}: {exc}") from exc


def located_lines(text: str, paged: bool) -> Iterable[tuple[int, int | None, str]]:
    """Yield global line number, optional PDF page, and visible line text."""
    page = 1
    for line_number, raw in enumerate(text.split("\n"), 1):
        parts = raw.split("\f")
        for part_index, part in enumerate(parts):
            visible = part.strip()
            if visible:
                yield line_number, page if paged else None, visible
            if part_index < len(parts) - 1:
                page += 1


def locator_for(entry: dict[str, Any], line_number: int, page: int | None) -> str:
    if page is not None:
        return f"P{page}:L{line_number}"
    return f"L{line_number}"


def output_contract(case: dict[str, Any]) -> Any:
    contract = case.get("output_contract", {})
    if isinstance(contract, str):
        try:
            return json.loads(contract)
        except json.JSONDecodeError:
            return {}
    return contract if contract is not None else {}


def contract_fields(contract: Any) -> list[str]:
    if isinstance(contract, list):
        return [str(item) for item in contract if isinstance(item, (str, int))]
    if not isinstance(contract, dict):
        return []
    required = [
        str(item) for item in contract.get("required", [])
        if isinstance(item, (str, int))
    ] if isinstance(contract.get("required"), list) else []

    def with_required(names: list[str]) -> list[str]:
        return names + [name for name in required if name not in names]

    properties = contract.get("properties")
    if isinstance(properties, dict):
        return with_required([str(key) for key in properties])
    fields = contract.get("fields")
    if isinstance(fields, list):
        names = []
        for item in fields:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                names.append(item["name"])
        if names:
            return with_required(names)
    ignored = {"$schema", "$id", "title", "description", "type", "required", "additionalProperties"}
    return with_required([str(key) for key in contract if key not in ignored])


def contract_spec(contract: Any, field: str) -> Any:
    if isinstance(contract, dict):
        properties = contract.get("properties")
        if isinstance(properties, dict):
            return properties.get(field, {})
        fields = contract.get("fields")
        if isinstance(fields, list):
            for item in fields:
                if isinstance(item, dict) and item.get("name") == field:
                    return item
        return contract.get(field, {})
    return {}


def normalize_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.casefold())


def default_for_spec(spec: Any) -> Any:
    if not isinstance(spec, dict):
        if isinstance(spec, list):
            return []
        return None
    if "default" in spec:
        return copy.deepcopy(spec["default"])
    properties = spec.get("properties")
    if isinstance(properties, dict):
        return {str(key): default_for_spec(value) for key, value in properties.items()}
    value_type = spec.get("type")
    if isinstance(value_type, list):
        value_type = next((item for item in value_type if item != "null"), None)
    if value_type == "array":
        return []
    if value_type == "object":
        return {}
    if value_type == "string":
        return ""
    # Unknown numeric/boolean values stay null rather than inventing a value;
    # post-projection schema validation turns non-nullable nulls into errors.
    return None


def expected_types(spec: Any) -> list[str]:
    if not isinstance(spec, dict):
        return []
    expected = spec.get("type", [])
    return [expected] if isinstance(expected, str) else list(expected) if isinstance(expected, list) else []


def compatible(value: Any, spec: Any) -> bool:
    expected = expected_types(spec)
    if not expected:
        return True
    if value is None:
        return "null" in expected
    checks = {
        "string": lambda item: isinstance(item, str),
        "array": lambda item: isinstance(item, list),
        "object": lambda item: isinstance(item, dict),
        "boolean": lambda item: isinstance(item, bool),
        "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "null": lambda item: item is None,
    }
    return any(checks.get(kind, lambda item: True)(value) for kind in expected)


def coerce_value(value: Any, spec: Any) -> Any:
    """Preserve populated content with safe, explicit type-aware serialization."""
    if value is None:
        return default_for_spec(spec)
    if compatible(value, spec):
        return value
    expected = expected_types(spec)
    if "string" in expected:
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    if "array" in expected:
        return value if isinstance(value, list) else [value]
    if "object" in expected and isinstance(value, str) and isinstance(spec, dict):
        properties = spec.get("properties", {})
        if isinstance(properties, dict):
            for candidate in ("text", "content", "markdown", "manuscript"):
                if candidate in properties:
                    return {candidate: value}
    # Retain the value for a post-merge validation diagnostic rather than
    # silently replacing substantive content with an empty default.
    return value


def strict_schema(contract: Any) -> bool:
    return (
        isinstance(contract, dict)
        and isinstance(contract.get("properties"), dict)
        and contract.get("additionalProperties") is False
    )


def schema_errors(value: Any, schema: Any, path: str = "$") -> list[str]:
    """Small deterministic validator for the contract features used here."""
    if not isinstance(schema, dict):
        return []
    errors: list[str] = []
    types = expected_types(schema)
    if types and not compatible(value, schema):
        errors.append(f"{path}: expected type {types}, got {type(value).__name__}")
        return errors
    if "enum" in schema and isinstance(schema["enum"], list) and value not in schema["enum"]:
        errors.append(f"{path}: value is not in the declared enum")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        if not isinstance(properties, dict):
            properties = {}
        for required in schema.get("required", []) if isinstance(schema.get("required"), list) else []:
            if required not in value:
                errors.append(f"{path}: required property {required!r} is missing")
        for key, item in value.items():
            if key in properties:
                errors.extend(schema_errors(item, properties[key], f"{path}.{key}"))
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: additional property {key!r} is not allowed")
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            errors.extend(schema_errors(item, schema["items"], f"{path}[{index}]"))
    return errors


def canonical_value(field: str, canonical: dict[str, Any]) -> Any:
    key = normalize_key(field)
    facts = canonical.get("fact_source_map", [])
    groups = {
        "step": [item for item in facts if item.get("category") == "step"],
        "setting": [item for item in facts if item.get("category") == "setting"],
        "parameter": [item for item in facts if item.get("category") == "parameter"],
        "dataset": [item for item in facts if item.get("category") == "dataset"],
        "control": [item for item in facts if item.get("category") == "control"],
        "reproducibility": [item for item in facts if item.get("category") == "reproducibility"],
        "limitation": [item for item in facts if item.get("category") == "limitation"],
    }
    direct = {
        "caseid": "case_id", "inputid": "case_id", "id": "case_id",
        "status": "status", "executionstatus": "status", "runstatus": "status",
        "mainresult": "main_result", "result": "main_result", "chapter": "main_result",
        "manuscript": "main_result", "manuscriptmarkdown": "main_result", "manuscriptmd": "main_result",
        "editablemanuscript": "main_result", "fullchapter": "main_result",
        "content": "main_result", "draft": "main_result",
        "methodsandexperiments": "main_result", "methodsandexperiment": "main_result",
        "methodschapter": "main_result", "experimentschapter": "main_result",
        "methodssection": "main_result", "experimentssection": "main_result",
        "artifacts": "artifacts", "artifactlist": "artifacts", "files": "artifacts",
        "outputfiles": "artifacts", "deliverables": "artifacts",
        "facts": "fact_source_map", "evidence": "fact_source_map", "sources": "fact_source_map",
        "sourcemap": "fact_source_map", "sourcemapping": "fact_source_map",
        "factsourcemap": "fact_source_map", "evidencemap": "fact_source_map",
        "evidencesourcemap": "fact_source_map", "sourceevidencemap": "fact_source_map",
        "factsources": "fact_source_map", "factsourcetable": "fact_source_map",
        "provenance": "fact_source_map", "citations": "fact_source_map",
        "uncertainty": "uncertainties", "uncertainties": "uncertainties", "gaps": "uncertainties",
        "materialgaps": "uncertainties", "missinginformation": "uncertainties",
        "authorquestions": "uncertainties", "confirmationitems": "uncertainties",
        "changes": "changes", "changelog": "changes", "changerecords": "changes",
        "revisions": "changes", "revisionrecords": "changes", "diff": "changes",
        "verification": "verification", "validation": "verification",
        "audit": "audit",
    }
    if key in direct:
        return copy.deepcopy(canonical.get(direct[key]))
    if key in {"parameter", "parameters", "parametertable", "parametertablewithsources"}:
        return copy.deepcopy(groups["parameter"])
    if key in {"step", "steps", "procedure", "procedures", "methodsteps"}:
        return copy.deepcopy(groups["step"])
    if key in {"setting", "settings", "experimentalsetting", "experimentalsettings", "experimentsetup"}:
        return copy.deepcopy(groups["setting"])
    if key in {"dataset", "datasets", "datasplit", "datasplits", "datasetsplit", "datasetsplits", "datasetsandsplits"}:
        return copy.deepcopy(groups["dataset"])
    if key in {
        "control", "controls", "baseline", "baselines", "comparison", "comparisons",
        "controlcomparison", "controlcomparisons", "controlsandcomparisons", "baselinesandcontrols",
    }:
        return copy.deepcopy(groups["control"])
    if key in {"limitation", "limitations", "applicability", "boundaryconditions"}:
        return copy.deepcopy(canonical.get("uncertainties", []) + groups["limitation"])
    if key in {
        "reproducibility", "reproduction", "reproductionchecklist", "reproducibilitychecklist",
        "commands", "runcommands",
    }:
        return copy.deepcopy(groups["reproducibility"])
    return copy.deepcopy(canonical.get(field))


def project_result(contract: Any, canonical: dict[str, Any], case_id: str) -> dict[str, Any]:
    result = {} if strict_schema(contract) else copy.deepcopy(canonical)
    for field in contract_fields(contract):
        spec = contract_spec(contract, field)
        value = coerce_value(canonical_value(field, canonical), spec)
        result[field] = value
    # The runtime contract requires case_id even for a strict schema. If that
    # schema omits it while forbidding additions, validation reports the clash.
    result["case_id"] = case_id
    return result


def command_init(args: argparse.Namespace) -> dict[str, Any]:
    started = monotonic()
    input_dir = Path(args.input).resolve()
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    if not input_dir.is_dir():
        raise WorkbenchError(f"Input directory does not exist: {input_dir}")
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)

    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    case = read_json(case_path, {})
    if not isinstance(case, dict):
        raise WorkbenchError("case.json must contain a JSON object")
    raw_case_id = case.get("case_id", case.get("id"))
    case_id = str(raw_case_id) if raw_case_id not in (None, "") else "unknown"
    contract = output_contract(case)
    fields = contract_fields(contract)
    result_path = output / "result.json"
    if result_path.exists():
        existing = read_json(result_path)
        if not isinstance(existing, dict) or existing.get("case_id") != case_id:
            raise WorkbenchError(
                "Existing result.json belongs to another case or lacks the correct case_id; "
                "use fresh work/output directories rather than mixing cases"
            )

    # Persist a contract-shaped honest partial before traversal, hashing, or PDF
    # extraction. This is the timeout-safe floor, not a completed answer.
    if not result_path.exists():
        canonical = {
            "case_id": case_id,
            "status": "partial",
            "main_result": "",
            "artifacts": [],
            "fact_source_map": [],
            "uncertainties": [
                {
                    "kind": "incomplete",
                    "description": "Initialization only; the requested artifact has not yet been drafted.",
                    "status": "open",
                }
            ],
            "changes": [],
            "verification": {},
            "audit": {"status": "not_run"},
        }
        write_json(result_path, project_result(contract, canonical, case_id))
    write_json(work / "case_snapshot.json", case)
    write_json(work / "contract.json", {"output_contract": contract, "fields": fields})
    write_json(work / "requirements.json", {
        "case_id": case_id,
        "baseline_categories": {key: sorted(value) for key, value in CATEGORY_GROUPS.items()},
        "output_contract_fields": fields,
        "instruction_sources": ["task.md", "case.json"],
        "note": "Add task-specific requirements; do not infer coverage solely from draft contents.",
    })
    if task_path.exists():
        (work / "task_snapshot.md").write_text(task_path.read_text(encoding="utf-8"), encoding="utf-8")

    errors: list[str] = []
    files: list[Path] = []
    inventory_truncated = False
    for path in input_dir.rglob("*"):
        if path.is_file() and not path.is_symlink():
            files.append(path)
            if len(files) >= MAX_INPUT_FILES:
                inventory_truncated = True
                break
    files.sort(key=lambda path: str(path.relative_to(input_dir)))
    if inventory_truncated:
        errors.append(f"Inventory stopped at {MAX_INPUT_FILES} files; inspect task-referenced files directly")

    text_dir = work / "source_text"
    text_dir.mkdir(parents=True, exist_ok=True)
    sources: list[dict[str, Any]] = []
    material_index = 0
    for path in files:
        relative = str(path.relative_to(input_dir))
        role = "instruction" if path in {case_path, task_path} else "material"
        if path == case_path:
            source_id = "CASE"
        elif path == task_path:
            source_id = "TASK"
        else:
            material_index += 1
            source_id = f"S{material_index:03d}"
        extension = path.suffix.casefold()
        entry: dict[str, Any] = {
            "source_id": source_id, "path": relative, "role": role,
            "extension": extension, "status": "pending",
        }
        destination = text_dir / f"{source_id}.txt"
        try:
            # Never let a previous initialization's text satisfy this source.
            if destination.exists():
                destination.unlink()
            entry["size_bytes"] = path.stat().st_size
            entry["sha256"] = sha256_file(path)
            remaining = INIT_BUDGET_SECONDS - (monotonic() - started)
            if remaining <= 0 and role == "material":
                entry["status"] = "deferred_budget"
                entry["problem"] = "Automatic extraction budget exhausted; inspect this file directly if task-relevant"
            elif extension == ".pdf":
                executable = shutil.which("pdftotext")
                if not executable:
                    entry["status"] = "tool_unavailable"
                    entry["problem"] = "pdftotext not found; use provided PDF rendering/OCR tools"
                else:
                    completed = subprocess.run(
                        [executable, "-layout", str(path), str(destination)],
                        capture_output=True, text=True,
                        timeout=max(1, min(PDF_TIMEOUT_SECONDS, int(remaining))), check=False,
                    )
                    if completed.returncode != 0:
                        entry["status"] = "extraction_failed"
                        entry["problem"] = (completed.stderr or "pdftotext failed")[-500:]
                    else:
                        entry["status"] = "extracted"
            elif entry["size_bytes"] > MAX_TEXT_BYTES:
                entry["status"] = "too_large"
                entry["problem"] = f"Automatic text indexing is limited to {MAX_TEXT_BYTES} bytes"
            elif extension == ".docx":
                destination.write_text(extract_docx(path), encoding="utf-8")
                entry["status"] = "extracted"
                entry["note"] = "DOCX body paragraphs and table rows; Table/Row/Cell labels are generated structural annotations. Inspect the original for merged/nested cells, layout, equations, headers, and figures"
            elif extension == ".ipynb":
                destination.write_text(extract_ipynb(path), encoding="utf-8")
                entry["status"] = "extracted"
            elif extension in TEXT_EXTENSIONS or entry["size_bytes"] == 0:
                text, replaced = decode_text(path.read_bytes())
                destination.write_text(text, encoding="utf-8")
                entry["status"] = "extracted_with_replacement" if replaced else "extracted"
                if replaced:
                    entry["problem"] = "Invalid UTF-8 bytes were replaced; verify affected evidence in the original"
            else:
                entry["status"] = "unsupported"
                entry["problem"] = "No automatic extractor for this file type; inspect with an appropriate runtime tool"
        except (OSError, UnicodeError, WorkbenchError, subprocess.SubprocessError) as exc:
            entry["status"] = "extraction_failed"
            entry["problem"] = str(exc)[:500]

        if destination.exists():
            text = destination.read_text(encoding="utf-8")
            if text.strip():
                entry["text_path"] = str(destination.relative_to(work))
                entry["line_count"] = len(text.split("\n"))
                if entry["status"] == "extraction_failed":
                    entry["status"] = "partial_extraction"
                if extension == ".pdf":
                    entry["page_count"] = max(1, text.count("\f") + (0 if text.endswith("\f") else 1))
                    entry["locator_type"] = "PDF page and extracted-text global line"
                elif extension == ".docx":
                    entry["locator_type"] = "extracted paragraph line"
                else:
                    entry["locator_type"] = "extracted-text line"
            elif entry["status"] in {"extracted", "extracted_with_replacement"}:
                entry["status"] = "empty_extraction"
                entry["problem"] = "Extraction produced no text; inspect/render the original or use OCR"
        if entry["status"] not in {"extracted", "extracted_with_replacement"}:
            errors.append(f"{relative}: {entry.get('problem', entry['status'])}")
        sources.append(entry)

    catalog = {
        "tool_version": TOOL_VERSION,
        "generated_at": now_iso(),
        "input_dir": str(input_dir),
        "case_id": case_id,
        "material_count": sum(item["role"] == "material" for item in sources),
        "sources": sources,
        "errors": errors,
        "inventory_truncated": inventory_truncated,
        "init_budget_seconds": INIT_BUDGET_SECONDS,
        "elapsed_seconds": round(monotonic() - started, 3),
        "note": "Extracted text is an index, not a substitute for inspecting originals when layout or rendering matters.",
    }
    write_json(work / "source_catalog.json", catalog)
    return {
        "ok": True,
        "case_id": case_id,
        "files_seen": len(files),
        "inventory_truncated": inventory_truncated,
        "materials_seen": catalog["material_count"],
        "sources_extracted": sum(item["status"] in {"extracted", "extracted_with_replacement"} for item in sources),
        "source_errors": len(errors),
        "contract_fields": fields,
        "catalog": str(work / "source_catalog.json"),
        "partial_result": str(result_path),
        "elapsed_seconds": catalog["elapsed_seconds"],
    }


def command_search(args: argparse.Namespace) -> dict[str, Any]:
    work = Path(args.work).resolve()
    catalog = read_json(work / "source_catalog.json")
    if not isinstance(catalog, dict) or not isinstance(catalog.get("sources"), list):
        raise WorkbenchError("Run init first; source_catalog.json is missing or invalid")
    queries = [query.casefold() for query in args.query if query.strip()]
    if not queries:
        raise WorkbenchError("At least one nonempty search query is required")
    results: list[dict[str, Any]] = []
    for entry in catalog["sources"]:
        if not isinstance(entry, dict) or "text_path" not in entry:
            continue
        if args.source and entry.get("source_id") != args.source:
            continue
        if args.materials_only and entry.get("role") != "material":
            continue
        lines = list(located_lines(source_text(work, entry), entry.get("extension") == ".pdf"))
        for index, (line_number, page, line) in enumerate(lines):
            folded = line.casefold()
            if not any(query in folded for query in queries):
                continue
            start = max(0, index - args.context)
            end = min(len(lines), index + args.context + 1)
            snippet = "\n".join(item[2] for item in lines[start:end])[:1200]
            results.append({
                "source_id": entry.get("source_id"),
                "path": entry.get("path"),
                "locator": locator_for(entry, line_number, page),
                "snippet": snippet,
            })
            if len(results) >= args.limit:
                return {"ok": True, "count": len(results), "truncated": True, "results": results}
    return {"ok": True, "count": len(results), "truncated": False, "results": results}


def command_candidates(args: argparse.Namespace) -> dict[str, Any]:
    work = Path(args.work).resolve()
    catalog = read_json(work / "source_catalog.json")
    if not isinstance(catalog, dict) or not isinstance(catalog.get("sources"), list):
        raise WorkbenchError("Run init first; source_catalog.json is missing or invalid")
    if args.source:
        selected = next(
            (
                entry for entry in catalog["sources"]
                if isinstance(entry, dict)
                and entry.get("source_id") == args.source
                and entry.get("role") == "material"
            ),
            None,
        )
        if selected is None:
            raise WorkbenchError(f"Unknown source_id {args.source!r} among catalogued materials")
    destination = Path(args.output).resolve() if args.output else work / "parameter_candidates.jsonl"
    destination.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    per_source: dict[str, int] = {}
    with destination.open("w", encoding="utf-8") as handle:
        for entry in catalog["sources"]:
            if entry.get("role") != "material" or "text_path" not in entry:
                continue
            if args.source and entry.get("source_id") != args.source:
                continue
            for line_number, page, line in located_lines(source_text(work, entry), entry.get("extension") == ".pdf"):
                if len(line) > 1200 or not NUMBER.search(line):
                    continue
                match = KEY_VALUE.match(line)
                if not match:
                    match = CLI_VALUE.search(line)
                if not match and not PARAMETER_HINTS.search(line):
                    continue
                count += 1
                source_id = str(entry.get("source_id"))
                record = {
                    "candidate_id": f"P{count:04d}",
                    "key": match.group("key").strip() if match else None,
                    "value": match.group("value").strip().strip("\"'")[:160] if match else None,
                    "source_id": source_id,
                    "path": entry.get("path"),
                    "locator": locator_for(entry, line_number, page),
                    "snippet": line[:800],
                    "note": "Unverified candidate; inspect context, units, effective/default status, and scope.",
                }
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                per_source[source_id] = per_source.get(source_id, 0) + 1
                if count >= args.limit:
                    break
            if count >= args.limit:
                break
    return {
        "ok": True,
        "count": count,
        "truncated": count >= args.limit,
        "per_source": per_source,
        "source_id": args.source,
        "output": str(destination),
        "note": "Candidates are not validated experimental facts. Each run replaces the selected output file; use distinct paths when retaining multiple filtered runs.",
    }


def normalized_quote(text: str) -> str:
    return " ".join(text.split())


def decimal_tokens(text: str) -> set[Decimal]:
    cleaned = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)
    values: set[Decimal] = set()
    for token in NUMBER.findall(cleaned):
        try:
            values.add(Decimal(token))
        except InvalidOperation:
            continue
    return values


def value_numbers(value: Any) -> set[Decimal]:
    if isinstance(value, bool) or value is None:
        return set()
    if isinstance(value, (int, float, Decimal)):
        try:
            return {Decimal(str(value))}
        except InvalidOperation:
            return set()
    if isinstance(value, str):
        return decimal_tokens(value)
    if isinstance(value, list):
        numbers: set[Decimal] = set()
        for item in value:
            numbers.update(value_numbers(item))
        return numbers
    if isinstance(value, dict):
        numbers = set()
        for item in value.values():
            numbers.update(value_numbers(item))
        return numbers
    return set()


def quote_matches_locator(text: str, paged: bool, quote: str, locator: str) -> tuple[bool, str]:
    match = re.fullmatch(r"(?:P(?P<page>\d+):)?L(?P<line>\d+)", locator.strip())
    if not match:
        return False, "locator must have form L<line> or P<page>:L<line>"
    expected_line = int(match.group("line"))
    expected_page = int(match.group("page")) if match.group("page") else None
    if paged and expected_page is None:
        return False, "PDF locator must include a page"
    if not paged and expected_page is not None:
        return False, "non-PDF locator must not include a page"
    quote_line_count = max(1, len(quote.splitlines()))
    selected: list[str] = []
    found_start = False
    for line_number, page, line in located_lines(text, paged):
        if line_number == expected_line and (expected_page is None or page == expected_page):
            found_start = True
        if found_start and line_number <= expected_line + quote_line_count + 8:
            if expected_page is None or page == expected_page:
                selected.append(line)
        if line_number > expected_line + quote_line_count + 8:
            break
    if not found_start or not selected:
        return False, "locator does not identify an extracted line on the stated page"
    quote_parts = quote.strip().splitlines()
    first_fragment = normalized_quote(quote_parts[0]) if quote_parts else ""
    if not first_fragment or first_fragment not in normalized_quote(selected[0]):
        return False, "quote does not match text beginning at the stated locator"
    if normalized_quote(quote) not in normalized_quote("\n".join(selected)):
        return False, "quote does not match the continuation at the stated locator"
    return True, ""


def empty_value(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def scoped_conflicts(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return differing values bound to the same category, name, and exact scope."""
    grouped: dict[tuple[str, str, str], dict[str, list[tuple[str, dict[str, Any]]]]] = {}
    for index, fact in enumerate(facts, 1):
        name = fact.get("name")
        scope = fact.get("scope", {})
        if fact.get("value") is None or not isinstance(name, str) or not isinstance(scope, dict):
            continue
        raw_id = fact.get("fact_id")
        fact_id = raw_id if isinstance(raw_id, str) and raw_id.strip() else f"row-{index}"
        signature = (str(fact.get("category")), name, json.dumps(scope, sort_keys=True, ensure_ascii=False))
        normalized_value = json.dumps(fact.get("value"), sort_keys=True, ensure_ascii=False)
        grouped.setdefault(signature, {}).setdefault(normalized_value, []).append((fact_id, fact))

    conflicts: list[dict[str, Any]] = []
    for (category, name, scope_json), values in grouped.items():
        if len(values) < 2:
            continue
        alternatives = [
            {
                "value": json.loads(value_json),
                "facts": entries,
            }
            for value_json, entries in values.items()
        ]
        conflicts.append({
            "category": category,
            "name": name,
            "scope": json.loads(scope_json),
            "alternatives": alternatives,
        })
    return conflicts


def automatic_scoped_conflict_gaps(
    facts: list[dict[str, Any]], existing: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Promote otherwise warning-only scoped conflicts into explicit uncertainties."""
    existing_ids = {gap.get("gap_id") for gap in existing}
    addressed_by_category: dict[str, set[str]] = {}
    for gap in existing:
        if gap.get("kind") != "conflict" or not isinstance(gap.get("category"), str):
            continue
        claims = gap.get("affected_claims", [])
        if isinstance(claims, list):
            addressed_by_category.setdefault(str(gap["category"]), set()).update(
                claim for claim in claims if isinstance(claim, str)
            )

    generated: list[dict[str, Any]] = []
    for conflict in scoped_conflicts(facts):
        category = str(conflict["category"])
        name = str(conflict["name"])
        scope = conflict["scope"]
        fact_ids = [
            fact_id
            for alternative in conflict["alternatives"]
            for fact_id, _fact in alternative["facts"]
        ]
        if set(fact_ids).issubset(addressed_by_category.get(category, set())):
            continue
        identity = json.dumps({
            "category": category, "name": name, "scope": scope, "fact_ids": fact_ids,
        }, sort_keys=True, ensure_ascii=False)
        gap_id = "AUTO-CONFLICT-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12].upper()
        if gap_id in existing_ids:
            continue
        competing_sources = [
            {
                "fact_id": fact_id,
                "source_id": fact.get("source_id"),
                "locator": fact.get("locator"),
                "value": alternative["value"],
            }
            for alternative in conflict["alternatives"]
            for fact_id, fact in alternative["facts"]
        ]
        scope_text = json.dumps(scope, ensure_ascii=False, sort_keys=True)
        generated.append({
            "gap_id": gap_id,
            "category": category,
            "kind": "conflict",
            "description": f"Sources report different values for {category} {name!r} in scope {scope_text}.",
            "source_id": None,
            "affected_claims": fact_ids,
            "competing_sources": competing_sources,
            "reproduction_impact": f"The effective value of {name} in scope {scope_text} is ambiguous; the affected procedure or comparison cannot be repeated unambiguously.",
            "needed_from_author": f"Which source gives the effective {name} for scope {scope_text}, and was one value explicitly overridden?",
            "severity": "blocking",
            "status": "open",
        })
    return generated


def audit_records(
    work: Path,
    chapter: str,
    facts: list[dict[str, Any]],
    gaps: list[dict[str, Any]],
    changes: list[dict[str, Any]],
    catalog: dict[str, Any],
    result: dict[str, Any],
    contract: Any,
) -> dict[str, Any]:
    warnings: list[str] = []
    blocking_warnings: list[str] = []
    errors: list[str] = []

    def provenance_warning(message: str) -> None:
        """Keep the diagnostic visible and prevent an unverified complete status."""
        warnings.append(message)
        blocking_warnings.append(message)

    if not chapter.strip() and result.get("status") != "failed":
        errors.append("chapter.md is empty")
    source_entries = {
        entry.get("source_id"): entry
        for entry in catalog.get("sources", [])
        if isinstance(entry, dict) and entry.get("source_id")
    }
    text_cache: dict[str, str] = {}
    seen_ids: set[str] = set()
    coverage_counts = {key: 0 for key in CATEGORY_GROUPS}
    coverage_gap_counts = {key: 0 for key in CATEGORY_GROUPS}

    for index, fact in enumerate(facts, 1):
        fact_id = fact.get("fact_id")
        if not isinstance(fact_id, str) or not fact_id.strip():
            provenance_warning(f"Fact row {index} lacks a nonempty string fact_id")
            fact_id = f"row-{index}"
        elif fact_id in seen_ids:
            provenance_warning(f"Duplicate fact_id: {fact_id}")
        seen_ids.add(str(fact_id))
        statement = fact.get("statement")
        if not isinstance(statement, str) or not statement.strip():
            provenance_warning(f"{fact_id}: statement is missing or not a string")
        category = fact.get("category")
        for group, categories in CATEGORY_GROUPS.items():
            if category in categories:
                coverage_counts[group] += 1
        expected_numbers = value_numbers(fact.get("value"))
        target = fact.get("target")
        if not isinstance(target, str) or not target:
            provenance_warning(f"{fact_id}: target is absent; evidence is not bound to chapter text")
        elif target not in chapter:
            provenance_warning(f"{fact_id}: target does not occur verbatim in chapter.md")
        elif expected_numbers and not expected_numbers.issubset(decimal_tokens(target)):
            warnings.append(f"{fact_id}: numeric value is not all present/equivalent in its chapter target")
        source_id = fact.get("source_id")
        entry = source_entries.get(source_id)
        if not entry:
            provenance_warning(f"{fact_id}: unknown source_id {source_id!r}")
        elif "text_path" not in entry:
            provenance_warning(f"{fact_id}: source {source_id} was not text-extracted ({entry.get('status')})")
        else:
            if entry.get("status") not in {"extracted", "extracted_with_replacement"}:
                warnings.append(f"{fact_id}: source {source_id} has non-final extraction status {entry.get('status')}")
            if source_id not in text_cache:
                text_cache[source_id] = source_text(work, entry)
            quote = fact.get("quote")
            quote_found = False
            if not isinstance(quote, str) or not quote.strip():
                provenance_warning(f"{fact_id}: quote is missing or not a string")
            elif normalized_quote(quote) not in normalized_quote(text_cache[source_id]):
                provenance_warning(f"{fact_id}: quote was not found in extracted source {source_id}; inspect original/extraction")
            else:
                quote_found = True
                if expected_numbers and not expected_numbers.issubset(decimal_tokens(quote)):
                    warnings.append(f"{fact_id}: numeric value is not all present/equivalent in quote; check row, unit, conversion, and scope")
            locator = fact.get("locator")
            if not isinstance(locator, str) or not locator.strip():
                provenance_warning(f"{fact_id}: locator is missing")
            elif quote_found:
                matches, problem = quote_matches_locator(
                    text_cache[source_id], entry.get("extension") == ".pdf", quote, locator
                )
                if not matches:
                    provenance_warning(f"{fact_id}: {problem}")
        if not entry or "text_path" not in entry:
            if not isinstance(fact.get("locator"), str) or not fact.get("locator", "").strip():
                provenance_warning(f"{fact_id}: locator is missing")
        if not isinstance(fact.get("scope", {}), dict):
            provenance_warning(f"{fact_id}: scope must be an object")

    for conflict in scoped_conflicts(facts):
        alternatives = [
            {
                "value": alternative["value"],
                "fact_ids": [fact_id for fact_id, _fact in alternative["facts"]],
            }
            for alternative in conflict["alternatives"]
        ]
        warnings.append(
            "Conflicting values for scoped fact "
            + json.dumps({
                "category": conflict["category"], "name": conflict["name"],
                "scope": conflict["scope"], "alternatives": alternatives,
            }, ensure_ascii=False)
        )

    for index, gap in enumerate(gaps, 1):
        gap_id = gap.get("gap_id", f"row-{index}")
        for group, categories in CATEGORY_GROUPS.items():
            if gap.get("category") in categories:
                coverage_gap_counts[group] += 1
        if not isinstance(gap.get("description"), str) or not gap.get("description", "").strip():
            warnings.append(f"Gap {gap_id}: description is missing")
        if gap.get("kind") == "conflict" and not gap.get("competing_sources"):
            warnings.append(f"Gap {gap_id}: conflict lacks competing_sources")
        if not isinstance(gap.get("needed_from_author"), str) or not gap.get("needed_from_author", "").strip():
            warnings.append(f"Gap {gap_id}: targeted author question is missing")
    for index, change in enumerate(changes, 1):
        if change.get("after") in (None, "") and change.get("before") in (None, ""):
            warnings.append(f"Change row {index} has neither before nor after text")

    coverage_override = read_json(work / "coverage.json", {})
    coverage: dict[str, Any] = {}
    for group, count in coverage_counts.items():
        gap_count = coverage_gap_counts[group]
        override = coverage_override.get(group) if isinstance(coverage_override, dict) else None
        if count + gap_count == 0 and isinstance(override, dict) and override.get("status") == "not_applicable" and override.get("reason"):
            coverage[group] = {"fact_count": 0, "gap_count": 0, "status": "not_applicable", "reason": override["reason"]}
        else:
            covered = count + gap_count > 0
            coverage[group] = {"fact_count": count, "gap_count": gap_count, "status": "covered" if covered else "uncovered"}
            if not covered:
                warnings.append(f"Baseline category {group} has no mapped facts or gaps; confirm scope or supply a not_applicable reason")

    missing_fields = [field for field in contract_fields(contract) if empty_value(result.get(field))]
    for field in missing_fields:
        warnings.append(f"Output-contract field is empty: {field}")

    # A required key whose projected value is still null or an empty string is
    # only a placeholder, not evidence that the requested field was answered.
    # Do not apply this gate to optional properties, explicit nullable types,
    # or legitimate empty lists/objects.
    if isinstance(contract, list):
        value_required_fields = set(contract_fields(contract))
    elif isinstance(contract, dict):
        raw_required = contract.get("required")
        if isinstance(raw_required, list):
            value_required_fields = {
                str(item) for item in raw_required if isinstance(item, (str, int))
            }
        elif isinstance(contract.get("fields"), list):
            value_required_fields = set()
            for item in contract["fields"]:
                if isinstance(item, str):
                    value_required_fields.add(item)
                elif (
                    isinstance(item, dict) and isinstance(item.get("name"), str)
                    and item.get("required", True) is not False
                    and item.get("optional", False) is not True
                ):
                    value_required_fields.add(item["name"])
        elif not isinstance(contract.get("properties"), dict):
            value_required_fields = set(contract_fields(contract))
        else:
            value_required_fields = set()
    else:
        value_required_fields = set()
    unresolved_required_fields = [
        field for field in contract_fields(contract)
        if field in value_required_fields
        and (result.get(field) is None or result.get(field) == "")
        and "null" not in expected_types(contract_spec(contract, field))
    ]
    for field in unresolved_required_fields:
        errors.append(
            f"Required output-contract field {field!r} remains null or an empty string "
            "without an explicit nullable type; supply its task-specific value or keep the run partial"
        )
    return {
        "tool_version": TOOL_VERSION,
        "generated_at": now_iso(),
        "scope": "Structural and selected provenance checks only; not proof of scientific correctness or complete source coverage.",
        "errors": errors,
        "warnings": warnings,
        "blocking_warnings": blocking_warnings,
        "counts": {
            "facts": len(facts), "gaps": len(gaps), "changes": len(changes),
            "errors": len(errors), "warnings": len(warnings),
            "blocking_warnings": len(blocking_warnings),
        },
        "coverage": coverage,
        "empty_output_contract_fields": missing_fields,
        "unresolved_required_fields": unresolved_required_fields,
    }


def automatic_extraction_gaps(
    catalog: dict[str, Any], existing: list[dict[str, Any]], run_status: str
) -> list[dict[str, Any]]:
    """Keep absent, failed, deferred, and wholly unindexed materials visible."""
    existing_ids = {gap.get("gap_id") for gap in existing}
    addressed_sources = {
        gap.get("source_id") for gap in existing
        if isinstance(gap.get("source_id"), str)
        and gap.get("kind") in {"unreadable", "tool_failure"}
    }
    generated: list[dict[str, Any]] = []
    materials = [
        entry for entry in catalog.get("sources", [])
        if isinstance(entry, dict) and entry.get("role") == "material"
    ]
    if not materials and "AUTO-NO-MATERIALS" not in existing_ids and not any(
        gap.get("kind") == "missing" and not gap.get("source_id") for gap in existing
    ):
        generated.append({
            "gap_id": "AUTO-NO-MATERIALS", "category": "reproducibility", "kind": "missing",
            "description": "No scientific material files were found in the supplied input; only instructions may be available.",
            "source_id": None, "affected_claims": [], "competing_sources": [],
            "reproduction_impact": "No source-grounded experimental procedure or parameter set can be reconstructed.",
            "needed_from_author": "Provide the paper, configuration, logs, code, data description, or author-confirmed experimental notes required by the task.",
            "severity": "blocking", "status": "open",
        })
    failed_statuses = {
        "tool_unavailable", "extraction_failed", "partial_extraction",
        "empty_extraction", "too_large", "metadata_failed",
    }
    for entry in materials:
        if entry.get("status") not in failed_statuses or entry.get("source_id") in addressed_sources:
            continue
        source_id = str(entry.get("source_id"))
        path = str(entry.get("path"))
        generated.append({
            "gap_id": f"AUTO-{source_id}",
            "category": "reproducibility",
            "kind": "tool_failure" if entry.get("status") == "tool_unavailable" else "unreadable",
            "description": f"{path}: {entry.get('problem', entry.get('status'))}",
            "source_id": source_id,
            "affected_claims": [], "competing_sources": [],
            "reproduction_impact": "Facts depending on this source remain unverified until the original is inspected with another route.",
            "needed_from_author": f"If the original cannot be rendered or parsed, provide a readable version of {path} or an alternative source.",
            "severity": "material", "status": "open",
        })
    usable = any(entry.get("status") in {"extracted", "extracted_with_replacement"} for entry in materials)
    summaries = [
        (
            "AUTO-DEFERRED", "deferred_budget", "tool_failure",
            "Automatic extraction deferred these paths at the time budget",
            "Directly inspect the task-referenced deferred files, or provide a smaller relevant source bundle.",
            True,
        ),
        (
            "AUTO-UNINDEXED", "unsupported", "unreadable",
            "No automatic text extractor handled these material paths",
            "Provide readable text equivalents or author-confirmed extractions for task-relevant files.",
            run_status == "failed" or not usable,
        ),
    ]
    for gap_id, source_status, kind, label, question, enabled in summaries:
        entries = [
            entry for entry in materials
            if entry.get("status") == source_status and entry.get("source_id") not in addressed_sources
        ]
        if not enabled or not entries or gap_id in existing_ids:
            continue
        paths = [str(entry.get("path")) for entry in entries]
        shown = ", ".join(paths[:8]) + (f", … ({len(paths)} total)" if len(paths) > 8 else "")
        generated.append({
            "gap_id": gap_id, "category": "reproducibility", "kind": kind,
            "description": f"{label}: {shown}", "source_id": None,
            "affected_claims": [], "competing_sources": [],
            "reproduction_impact": "Any required facts unique to these materials remain unverified by the automatic index.",
            "needed_from_author": question, "severity": "material", "status": "open",
        })
    return generated


def export_docx(chapter_path: Path, output: Path) -> tuple[bool, str]:
    executable = shutil.which("pandoc")
    if not executable:
        return False, "pandoc not found; Markdown preserved and DOCX not generated"
    destination = output / "methods_experiments.docx"
    try:
        completed = subprocess.run(
            [executable, str(chapter_path), "-o", str(destination)],
            capture_output=True, text=True, timeout=90, check=False,
        )
    except subprocess.SubprocessError as exc:
        return False, f"DOCX export failed: {exc}"
    if completed.returncode != 0:
        return False, "DOCX export failed: " + (completed.stderr or "unknown pandoc error")[-300:]
    return True, destination.name


def command_finalize(args: argparse.Namespace) -> dict[str, Any]:
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    case = read_json(work / "case_snapshot.json")
    if not isinstance(case, dict):
        raise WorkbenchError("Run init first; case_snapshot.json is missing or invalid")
    raw_case_id = case.get("case_id", case.get("id"))
    case_id = str(raw_case_id) if raw_case_id not in (None, "") else "unknown"
    catalog = read_json(work / "source_catalog.json")
    if not isinstance(catalog, dict) or not isinstance(catalog.get("sources"), list):
        raise WorkbenchError("Run init first; source_catalog.json is missing or invalid")
    contract = output_contract(case)
    status = args.status
    chapter_path = work / "chapter.md"
    chapter_available = chapter_path.exists()
    if not chapter_available and status != "failed":
        raise WorkbenchError("Missing /app/work/chapter.md; use --status failed only when no usable chapter exists")
    chapter = chapter_path.read_text(encoding="utf-8") if chapter_available else ""
    facts = read_jsonl(work / "facts.jsonl")
    gaps = read_jsonl(work / "gaps.jsonl")
    gaps.extend(automatic_extraction_gaps(catalog, gaps, status))
    gaps.extend(automatic_scoped_conflict_gaps(facts, gaps))
    changes = read_jsonl(work / "changes.jsonl")
    verification = read_json(work / "verification.json", {})
    if not isinstance(verification, dict):
        raise WorkbenchError("verification.json must contain a JSON object")
    extra = read_json(work / "result_extra.json", {})
    if not isinstance(extra, dict):
        raise WorkbenchError("result_extra.json must contain a JSON object")

    source_entries = {
        entry.get("source_id"): entry for entry in catalog["sources"] if isinstance(entry, dict)
    }
    enriched_facts: list[dict[str, Any]] = []
    for fact in facts:
        item = copy.deepcopy(fact)
        source = source_entries.get(item.get("source_id"), {})
        item["source_path"] = source.get("path")
        item["source_sha256"] = source.get("sha256")
        enriched_facts.append(item)

    chapter_output = output / "methods_experiments.md"
    if chapter_available:
        chapter_output.write_text(chapter, encoding="utf-8")
    write_json(output / "evidence.json", enriched_facts)
    write_json(output / "uncertainty.json", gaps)
    write_json(output / "changes.json", changes)
    artifacts = ["evidence.json", "uncertainty.json", "changes.json"]
    if chapter_available:
        artifacts.insert(0, "methods_experiments.md")
    if verification:
        write_json(output / "verification.json", verification)
        artifacts.append("verification.json")
    export_warnings: list[str] = []
    if args.docx and chapter_available:
        exported, message = export_docx(chapter_path, output)
        if exported:
            artifacts.append(message)
        else:
            export_warnings.append(message)
            if status == "complete":
                status = "partial"

    canonical = {
        "case_id": case_id,
        "status": status,
        "main_result": chapter,
        "artifacts": artifacts + ["audit.json"],
        "fact_source_map": enriched_facts,
        "uncertainties": gaps,
        "changes": changes,
        "verification": verification,
        "audit": {},
    }
    declared_fields = set(contract_fields(contract))
    protected_fields = set(canonical) - declared_fields - {"case_id"}
    illegal_overrides = sorted(key for key in extra if key in protected_fields)
    if illegal_overrides:
        raise WorkbenchError(
            "result_extra.json may not replace canonical fields absent from the contract: "
            + ", ".join(illegal_overrides)
        )
    result = project_result(contract, canonical, case_id)
    result.update(extra)
    result["case_id"] = case_id
    result["status"] = status
    audit = audit_records(work, chapter, enriched_facts, gaps, changes, catalog, result, contract)
    if strict_schema(contract) and "status" not in declared_fields:
        result.pop("status", None)
    audit["errors"].extend(schema_errors(result, contract))
    audit["source_inventory"] = {
        "errors": catalog.get("errors", []),
        "inventory_truncated": catalog.get("inventory_truncated", False),
        "deferred_sources": [
            item.get("path") for item in catalog.get("sources", [])
            if isinstance(item, dict) and item.get("status") == "deferred_budget"
        ],
    }
    if catalog.get("inventory_truncated"):
        audit["warnings"].append("Source inventory was truncated; task-referenced files still require direct inspection")
    if audit["source_inventory"]["deferred_sources"]:
        audit["warnings"].append("Some sources were deferred at the automatic extraction budget; inspect only task-relevant paths")
    audit["warnings"] = export_warnings + audit["warnings"]
    if (audit["errors"] or audit["blocking_warnings"]) and status == "complete":
        status = "partial"
    if not chapter.strip() and status != "failed":
        status = "failed"
    if not strict_schema(contract) or "status" in declared_fields:
        result["status"] = status
    audit["counts"]["errors"] = len(audit["errors"])
    audit["counts"]["warnings"] = len(audit["warnings"])

    def audit_payload() -> dict[str, Any]:
        return {
            "errors": audit["errors"], "warnings": audit["warnings"],
            "coverage": audit["coverage"], "source_inventory": audit["source_inventory"],
            "unresolved_required_fields": audit["unresolved_required_fields"],
        }

    if not strict_schema(contract) or "audit" in declared_fields:
        result["audit"] = coerce_value(audit_payload(), contract_spec(contract, "audit"))
    final_schema_errors = schema_errors(result, contract)
    new_schema_errors = [item for item in final_schema_errors if item not in audit["errors"]]
    if new_schema_errors:
        audit["errors"].extend(new_schema_errors)
        audit["counts"]["errors"] = len(audit["errors"])
        if status == "complete":
            status = "partial"
        if not strict_schema(contract) or "status" in declared_fields:
            result["status"] = status
        if not strict_schema(contract) or "audit" in declared_fields:
            result["audit"] = coerce_value(audit_payload(), contract_spec(contract, "audit"))
    write_json(output / "audit.json", audit)
    write_json(output / "result.json", result)
    return {
        "ok": True,
        "case_id": case_id,
        "status": status,
        "result": str(output / "result.json"),
        "artifacts": result.get("artifacts", artifacts),
        "errors": audit["errors"],
        "warning_count": len(audit["warnings"]),
        "warnings_preview": audit["warnings"][:8],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=TOOL_VERSION)
    subparsers = parser.add_subparsers(dest="command", required=True)

    init = subparsers.add_parser("init", help="Inventory input and write an early partial result")
    init.add_argument("--input", default="/input")
    init.add_argument("--work", default="/app/work")
    init.add_argument("--output", default="/app/output")
    init.set_defaults(func=command_init)

    search = subparsers.add_parser("search", help="Literal, case-insensitive source search with locators")
    search.add_argument("--work", default="/app/work")
    search.add_argument("--query", nargs="+", required=True)
    search.add_argument("--source")
    search.add_argument("--context", type=int, choices=range(0, 4), default=0)
    search.add_argument("--limit", type=int, default=20)
    search.add_argument("--materials-only", action="store_true")
    search.set_defaults(func=command_search)

    candidates = subparsers.add_parser("candidates", help="Mine unverified numeric parameter candidates")
    candidates.add_argument("--work", default="/app/work")
    candidates.add_argument("--output")
    candidates.add_argument("--source", help="Restrict extraction to one catalogued material source_id")
    candidates.add_argument("--limit", type=int, default=500)
    candidates.set_defaults(func=command_candidates)

    finalize = subparsers.add_parser("finalize", help="Write deliverables, audit provenance, and project the output contract")
    finalize.add_argument("--work", default="/app/work")
    finalize.add_argument("--output", default="/app/output")
    finalize.add_argument("--status", choices=["complete", "partial", "failed"], required=True)
    finalize.add_argument("--docx", action="store_true", help="Also export DOCX using pandoc when available")
    finalize.set_defaults(func=command_finalize)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if hasattr(args, "limit") and args.limit < 1:
        parser.error("--limit must be positive")
    try:
        result = args.func(args)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (WorkbenchError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
