#!/usr/bin/env python3
"""Evidence-closed introduction and related-work workbench (stdlib core).

The model owns reading and prose. This program owns inventories, exact locator
checks, citation rendering, deterministic IDs/order, and result.json projection.
"""
from __future__ import annotations

import argparse
import copy
import csv
import datetime as _dt
from decimal import Decimal, InvalidOperation
import hashlib
import html.parser
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

VERSION = "1.2.0"
ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
KEY_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")
CLAIM_MARKER = re.compile(r"\[\[claim:([A-Za-z][A-Za-z0-9_-]{0,63})\]\]")
GAP_MARKER = re.compile(r"\[\[gap:([A-Za-z][A-Za-z0-9_-]{0,63})\]\]")
CONTRIBUTION_MARKER = re.compile(r"\[\[contribution:([A-Za-z][A-Za-z0-9_-]{0,63})\]\]")
ANY_MARKER = re.compile(r"\[\[(?:claim|gap|contribution):[A-Za-z][A-Za-z0-9_-]{0,63}\]\]")
NUMBER_RE = re.compile(r"(?<![A-Za-z])[-+]?\d[\d,]*(?:\.\d+)?(?:\s*(?:%|ppm|ppb))?(?![A-Za-z])")
COMPARATIVE_RE = re.compile(
    r"\b(?:improv\w*|outperform\w*|superior|significant(?:ly)?|increase[sd]?|decrease[sd]?|"
    r"reduce[sd]?|better|higher|lower|state[- ]of[- ]the[- ]art|sota)\b|提高|提升|优于|显著|降低|减少|最先进",
    re.I,
)
GLOBAL_NOVELTY_RE = re.compile(
    r"\b(?:no (?:prior|previous) work|first[- ]ever|for the first time|unprecedented)\b|首次|无前例|无人研究",
    re.I,
)
TEXT_SUFFIXES = {".txt", ".md", ".csv", ".tsv", ".bib", ".json", ".jsonl", ".yaml", ".yml", ".xml", ".html", ".htm", ".tex"}
CLAIM_TYPES = {"external_fact", "external_limitation", "target_method", "target_result", "synthesis", "author_proposal"}
ROLES = {"background", "related_work", "gap", "contributions"}
STATUS_COMPLETE = ("complete", "completed", "success")
STATUS_PARTIAL = ("partial", "incomplete")
STATUS_FAILED = ("failed", "failure")


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def norm(value: object) -> str:
    text = "" if value is None else str(value)
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def field_norm(value: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def numeric_token_key(token: object) -> tuple[Decimal, str] | None:
    """Compare ordinary numeric notation numerically while preserving unit identity."""
    compact = norm(token).replace(",", "").replace(" ", "")
    match = re.fullmatch(r"([-+]?\d+(?:\.\d+)?)(%|ppm|ppb)?", compact, re.I)
    if not match:
        return None
    try:
        return Decimal(match.group(1)), (match.group(2) or "").lower()
    except InvalidOperation:
        return None


def numeric_token_keys(text: object) -> list[tuple[Decimal, str]]:
    return [key for token in NUMBER_RE.findall(str(text)) if (key := numeric_token_key(token)) is not None]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_utf8(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def atomic_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def write_json(path: Path, value: object) -> None:
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def load_json(path: Path) -> object:
    return json.loads(read_utf8(path))


def relative_to(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def work_path(work: Path, value: str) -> Path:
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = work / candidate
    resolved = candidate.resolve()
    try:
        resolved.relative_to(work.resolve())
    except ValueError as exc:
        raise ValueError(f"Text path must be inside the run work directory: {value}") from exc
    return resolved


class _HTMLText(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"p", "div", "section", "article", "tr", "li", "h1", "h2", "h3", "br"}:
            self.parts.append("\n")


def markup_text(text: str, suffix: str) -> str:
    try:
        if suffix in {".html", ".htm"}:
            parser = _HTMLText()
            parser.feed(text)
            return "".join(parser.parts)
        if suffix == ".xml":
            root = ET.fromstring(text)
            return "\n".join(norm(part) for part in root.itertext() if norm(part))
    except Exception:
        return text
    return text


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        data = archive.read("word/document.xml")
    root = ET.fromstring(data)
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs: list[str] = []
    for paragraph in root.iter(ns + "p"):
        value = "".join(node.text or "" for node in paragraph.iter(ns + "t"))
        if value.strip():
            paragraphs.append(value)
    return "\n\n".join(paragraphs)


def role_hint(relative_path: str) -> str:
    lower = relative_path.lower()
    name = Path(lower).name
    if name == "task.md":
        return "instructions"
    if name == "case.json":
        return "case_input"
    if any(token in lower for token in ("target", "main_paper", "manuscript", "source_paper")):
        return "target_candidate"
    if any(token in lower for token in ("reference", "bibliograph", "cited", "prior")):
        return "reference_candidate"
    if any(token in lower for token in ("supp", "appendix")):
        return "supplement_candidate"
    return "unclassified_material"


def split_pdf_pages(text: str) -> list[str]:
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return pages


def save_extracted_text(source: dict, text: str, work: Path, pages: list[str] | None = None, page_numbers: list[int] | None = None) -> None:
    text_rel = f"extracted/{source['id']}.txt"
    atomic_text(work / text_rel, text)
    source["text_path"] = text_rel
    source["text_sha256"] = sha256_bytes(text.encode("utf-8"))
    source["text_chars"] = len(text)
    if pages is not None:
        if page_numbers is not None and (len(page_numbers) != len(pages) or any(number < 1 for number in page_numbers) or len(set(page_numbers)) != len(page_numbers)):
            raise ValueError("Physical PDF page numbers must be positive, unique, and aligned with extracted pages")
        numbers = page_numbers or list(range(1, len(pages) + 1))
        page_dir = work / "extracted" / (source["id"] + ".pages")
        page_dir.mkdir(parents=True, exist_ok=True)
        source["page_files"] = []
        for page_number, page_content in zip(numbers, pages):
            page_path = page_dir / f"{page_number:04d}.txt"
            atomic_text(page_path, page_content)
            source["page_files"].append({"page": page_number, "path": relative_to(page_path, work)})
        source["page_count"] = len(pages)
    else:
        source["page_files"] = []
        source.pop("page_count", None)


def extract_source(path: Path, source: dict, work: Path, timeout: int) -> None:
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            executable = shutil.which("pdftotext")
            if not executable:
                source["extraction_status"] = "unreadable"
                source["error"] = "pdftotext is unavailable; use the declared PDF render/OCR fallback."
                return
            completed = subprocess.run(
                [executable, "-layout", "-enc", "UTF-8", str(path), "-"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                check=False,
            )
            if completed.returncode != 0:
                source["extraction_status"] = "unreadable"
                source["error"] = completed.stderr.decode("utf-8", "replace")[-1000:]
                return
            text = completed.stdout.decode("utf-8", "replace")
            pages = split_pdf_pages(text)
            save_extracted_text(source, text, work, pages)
            source["extraction_status"] = "full_text" if norm(text) else "needs_ocr"
            if not norm(text):
                source["error"] = "No usable embedded text; render and OCR the actual PDF before using its claims."
            return
        if suffix == ".docx":
            text = docx_text(path)
            save_extracted_text(source, text, work)
            source["extraction_status"] = "full_text" if norm(text) else "unreadable"
            return
        if suffix in TEXT_SUFFIXES:
            raw = path.read_bytes()
            text = raw.decode("utf-8")
            text = markup_text(text, suffix)
            save_extracted_text(source, text, work)
            source["extraction_status"] = "full_text" if norm(text) else "metadata_only"
            return
        source["extraction_status"] = "metadata_only"
        source["error"] = "No deterministic text extractor for this file type; inspect with an appropriate declared tool."
    except UnicodeDecodeError as exc:
        source["extraction_status"] = "unreadable"
        source["error"] = f"UTF-8 decoding failed: {exc}"
    except (subprocess.TimeoutExpired, ET.ParseError, zipfile.BadZipFile, KeyError, OSError) as exc:
        source["extraction_status"] = "unreadable"
        source["error"] = f"{type(exc).__name__}: {exc}"


def inventory(input_dir: Path, work: Path, timeout: int = 45, budget: int = 180) -> dict:
    sources: list[dict] = []
    files = [p for p in input_dir.rglob("*") if p.is_file() and not p.is_symlink()]
    for index, path in enumerate(sorted(files, key=lambda p: p.relative_to(input_dir).as_posix()), 1):
        rel = path.relative_to(input_dir).as_posix()
        sources.append({
            "id": f"S{index:03d}",
            "relative_path": rel,
            "original_path": str(path.resolve()),
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
            "extension": path.suffix.lower(),
            "role_hint": role_hint(rel),
            "extraction_status": "pending",
            "text_path": None,
            "page_files": [],
        })
    priority = {"target_candidate": 0, "case_input": 1, "reference_candidate": 2, "supplement_candidate": 3, "unclassified_material": 4, "instructions": 5}
    deadline = time.monotonic() + max(0, budget)
    for source in sorted(sources, key=lambda item: (priority.get(item["role_hint"], 4), item["relative_path"])):
        remaining = deadline - time.monotonic()
        if remaining <= 0.05:
            source["extraction_status"] = "unreadable"
            source["error"] = "Extraction deferred at the aggregate budget guard; inspect this actual file with a bounded targeted extraction."
            continue
        extract_source(Path(source["original_path"]), source, work, max(0.1, min(timeout, remaining)))
    return {"schema_version": "1.0", "sources": sources, "aggregate_extraction_budget_seconds": budget}


def draft_template() -> dict:
    return {
        "schema_version": "1.2",
        "mode": "generate",
        "language": "en-US",
        "citation_style": "numeric",
        "target_source_ids": [],
        "manuscript": {
            "title": "",
            "sections": [
                {
                    "id": "introduction",
                    "heading": "Introduction",
                    "paragraphs": [
                        {"id": "P001", "role": "background", "text": ""},
                        {"id": "P002", "role": "gap", "text": ""},
                        {"id": "P003", "role": "contributions", "text": ""},
                    ],
                },
                {
                    "id": "related_work",
                    "heading": "Related Work",
                    "paragraphs": [{"id": "P004", "role": "related_work", "group_id": "R1", "text": ""}],
                },
            ],
        },
        "variants": {},
        "claims": [],
        "references": [],
        "related_work_groups": [
            {
                "id": "R1",
                "label": "",
                "organizing_dimension": "method_route",
                "rationale": "",
                "reference_keys": [],
                "comparison_dimensions": ["problem_setting", "method_route", "data_and_evaluation", "limitations"],
                "claim_ids": [],
            }
        ],
        "gaps": [],
        "contributions": [],
        "source_decisions": [],
        "changes": [],
        "uncertainties": [],
        "additional_sources": [],
        "result_overrides": {},
    }


def contract_view(contract: object) -> tuple[str, dict[str, object], set[str], bool]:
    """Return kind, field specs, required names, and whether extra keys are allowed."""
    if contract is None:
        return "none", {}, set(), True
    if isinstance(contract, list):
        fields = {}
        for item in contract:
            if isinstance(item, str):
                fields[item] = {"description": "string"}
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                fields[item["name"]] = {k: v for k, v in item.items() if k != "name"}
        return "field_list", fields, set(fields), True
    if not isinstance(contract, dict):
        return "unstructured", {}, set(), True
    if isinstance(contract.get("properties"), dict):
        required = set(contract.get("required", [])) if isinstance(contract.get("required"), list) else set()
        return "json_schema", dict(contract["properties"]), required, contract.get("additionalProperties") is not False
    if "fields" in contract:
        fields_value = contract["fields"]
        kind, fields, required, _ = contract_view(fields_value)
        if isinstance(contract.get("required"), list):
            required = set(contract["required"])
        return kind, fields, required, contract.get("additionalProperties") is not False
    if isinstance(contract.get("required_fields"), list):
        fields = {str(name): {"description": "string"} for name in contract["required_fields"]}
        return "required_fields", fields, set(fields), True
    reserved = {"type", "description", "title", "$schema", "additionalProperties"}
    fields = {k: v for k, v in contract.items() if k not in reserved}
    return "field_map", fields, set(fields), True


def infer_type(spec: object) -> str | None:
    if not isinstance(spec, dict):
        if isinstance(spec, str):
            lower = spec.lower()
            if lower.startswith(("array", "list")) or "array of" in lower or "list of" in lower:
                return "array"
            if "object" in lower or "mapping" in lower:
                return "object"
            if "boolean" in lower or "bool" in lower:
                return "boolean"
            if "integer" in lower or "number" in lower or "float" in lower:
                return "number"
            return "string"
        if isinstance(spec, list):
            return "array"
        if isinstance(spec, dict):
            return "object"
        return None
    value = spec.get("type")
    if isinstance(value, list):
        value = next((item for item in value if item != "null"), value[0] if value else None)
    if isinstance(value, str):
        return value
    if isinstance(spec.get("properties"), dict):
        return "object"
    if "items" in spec:
        return "array"
    if spec and not any(key in spec for key in ("description", "required", "enum", "default", "minimum", "maximum")):
        return "object"
    description = spec.get("description")
    return infer_type(description) if isinstance(description, str) else None


def skeleton(spec: object, name: str = "") -> object:
    if isinstance(spec, dict) and "default" in spec:
        return copy.deepcopy(spec["default"])
    kind = infer_type(spec)
    if kind == "object":
        if isinstance(spec, dict) and isinstance(spec.get("properties"), dict):
            return {key: skeleton(value, key) for key, value in spec["properties"].items()}
        if isinstance(spec, dict) and not any(k in spec for k in ("type", "description", "required", "items", "enum")):
            return {key: skeleton(value, key) for key, value in spec.items()}
        return {}
    if kind == "array":
        return []
    if kind == "string":
        if isinstance(spec, dict) and isinstance(spec.get("enum"), list) and field_norm(name) == "status":
            return choose_enum(spec["enum"], STATUS_PARTIAL)
        return ""
    return None


def choose_enum(options: list, preferred: tuple[str, ...]) -> object:
    for target in preferred:
        for option in options:
            if isinstance(option, str) and option.lower() == target:
                return option
    # Never silently turn a partial/failed run into the first (often complete) enum value.
    if preferred == STATUS_PARTIAL:
        for option in options:
            if isinstance(option, str) and option.lower() in STATUS_FAILED:
                return option
    if preferred == STATUS_COMPLETE:
        for option in options:
            if isinstance(option, str) and option.lower() in STATUS_PARTIAL:
                return option
    return None


def deep_merge(base: dict, overlay: dict) -> dict:
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_merge(base[key], value)
        else:
            base[key] = copy.deepcopy(value)
    return base


def formatted_reference(reference: dict) -> str:
    author_values = reference.get("authors", [])
    if not isinstance(author_values, list):
        author_values = []
    authors = ", ".join(str(author) for author in author_values) or "Unknown authors"
    year = reference.get("year") or "n.d."
    title = reference.get("title") or reference.get("key", "Untitled")
    venue = reference.get("venue") or "Source not reported"
    suffix = ""
    if reference.get("doi"):
        suffix = " DOI: " + str(reference["doi"]) + "."
    elif reference.get("url"):
        suffix = " " + str(reference["url"])
    return f"{authors} ({year}). {title}. {venue}.{suffix}".strip()


def public_source(source: dict, decisions: dict[str, dict]) -> dict:
    decision = decisions.get(source["id"], {})
    return {
        "source_id": source["id"],
        "path": source.get("relative_path") or source.get("url") or source.get("original_path"),
        "sha256": source.get("sha256"),
        "role_hint": source.get("role_hint"),
        "extraction_status": source.get("extraction_status"),
        "effective_access_scope": effective_scope(source, decisions),
        "page_count": source.get("page_count"),
        "decision": decision.get("decision"),
        "decision_reason": decision.get("reason"),
        "error": source.get("error"),
    }


def source_text(source: dict, work: Path) -> str:
    value = source.get("text_path")
    if not value:
        return ""
    try:
        path = work_path(work, value)
        return read_utf8(path) if path.is_file() else ""
    except (OSError, ValueError):
        return ""


def page_text(source: dict, work: Path, page: int) -> str:
    for item in source.get("page_files", []):
        if item.get("page") == page:
            try:
                path = work_path(work, item["path"])
                return read_utf8(path)
            except (OSError, ValueError, KeyError):
                return ""
    return ""


def parse_lines(value: object) -> tuple[int, int] | None:
    if value is None or value == "":
        return None
    match = re.fullmatch(r"\s*(\d+)(?:\s*[-:]\s*(\d+))?\s*", str(value))
    if not match:
        return None
    start = int(match.group(1))
    end = int(match.group(2) or start)
    return (start, end) if start >= 1 and end >= start else None


def add_issue(audit: dict, level: str, code: str, message: str, location: str = "") -> None:
    issue = {"code": code, "message": message, "location": location}
    if issue not in audit[level]:
        audit[level].append(issue)


def string_list(value: object, location: str, audit: dict) -> list[str]:
    if value is None:
        add_issue(audit, "errors", "invalid_string_list", f"{location} must be an array of strings, not null.", location)
        return []
    if not isinstance(value, list):
        add_issue(audit, "errors", "invalid_string_list", f"{location} must be an array of strings.", location)
        return []
    if any(not isinstance(item, str) for item in value):
        add_issue(audit, "errors", "invalid_string_list_item", f"{location} contains a non-string item.", location)
        return [item for item in value if isinstance(item, str)]
    return list(value)


def unique_map(items: object, label: str, audit: dict, id_key: str = "id") -> dict[str, dict]:
    result: dict[str, dict] = {}
    if not isinstance(items, list):
        add_issue(audit, "errors", "invalid_container", f"{label} must be an array.", label)
        return result
    for index, item in enumerate(items):
        location = f"{label}[{index}]"
        if not isinstance(item, dict):
            add_issue(audit, "errors", "invalid_record", f"{location} must be an object.", location)
            continue
        identifier = item.get(id_key)
        if not isinstance(identifier, str) or not (KEY_RE.fullmatch(identifier) if id_key == "key" else ID_RE.fullmatch(identifier)):
            add_issue(audit, "errors", "invalid_id", f"{location} has an invalid {id_key}.", location)
            continue
        if identifier in result:
            add_issue(audit, "errors", "duplicate_id", f"Duplicate {label} identifier {identifier}.", location)
            continue
        result[identifier] = item
    return result


def paragraphs(document: object, audit: dict, label: str = "manuscript") -> list[dict]:
    found: list[dict] = []
    if not isinstance(document, dict) or not isinstance(document.get("sections"), list):
        add_issue(audit, "errors", "invalid_manuscript", f"{label} must contain a sections array.", label)
        return found
    paragraph_ids: set[str] = set()
    section_ids: set[str] = set()
    for si, section in enumerate(document["sections"]):
        sloc = f"{label}.sections[{si}]"
        if not isinstance(section, dict):
            add_issue(audit, "errors", "invalid_section", f"{sloc} must be an object.", sloc)
            continue
        sid = section.get("id")
        if not isinstance(sid, str) or not ID_RE.fullmatch(sid) or sid in section_ids:
            add_issue(audit, "errors", "invalid_section_id", f"{sloc} has a missing, invalid, or duplicate id.", sloc)
        else:
            section_ids.add(sid)
        if not isinstance(section.get("paragraphs"), list):
            add_issue(audit, "errors", "invalid_paragraphs", f"{sloc}.paragraphs must be an array.", sloc)
            continue
        for pi, paragraph in enumerate(section["paragraphs"]):
            ploc = f"{sloc}.paragraphs[{pi}]"
            if not isinstance(paragraph, dict):
                add_issue(audit, "errors", "invalid_paragraph", f"{ploc} must be an object.", ploc)
                continue
            pid = paragraph.get("id")
            if not isinstance(pid, str) or not ID_RE.fullmatch(pid) or pid in paragraph_ids:
                add_issue(audit, "errors", "invalid_paragraph_id", f"{ploc} has a missing, invalid, or duplicate id.", ploc)
            else:
                paragraph_ids.add(pid)
            item = dict(paragraph)
            if not isinstance(item.get("role"), str):
                add_issue(audit, "errors", "invalid_paragraph_role", f"{ploc}.role must be a string.", ploc)
                item["role"] = ""
            if item.get("group_id") is not None and not isinstance(item.get("group_id"), str):
                add_issue(audit, "errors", "invalid_paragraph_group", f"{ploc}.group_id must be a string.", ploc)
                item["group_id"] = ""
            if not isinstance(item.get("text"), str):
                add_issue(audit, "errors", "invalid_paragraph_text", f"{ploc}.text must be a string.", ploc)
                item["text"] = ""
            item["section_id"] = sid
            item["section_heading"] = section.get("heading", "")
            item["document_label"] = label
            item["location"] = ploc
            found.append(item)
    return found


def marker_locations(items: list[dict], pattern: re.Pattern, identifier: str) -> list[dict]:
    return [item for item in items if identifier in pattern.findall(str(item.get("text", "")))]


def surname(author: str) -> str:
    author = norm(author)
    if "," in author:
        return author.split(",", 1)[0].strip()
    parts = author.split()
    return parts[-1] if len(parts) > 1 and re.search(r"[A-Za-z]", author) else author


def citation_label(reference: dict) -> str:
    authors = reference.get("authors") or []
    year = reference.get("year") or "n.d."
    if not authors:
        lead = reference.get("key", "Unknown")
    elif len(authors) == 1:
        lead = surname(str(authors[0]))
    elif len(authors) == 2:
        lead = f"{surname(str(authors[0]))} & {surname(str(authors[1]))}"
    else:
        lead = f"{surname(str(authors[0]))} et al."
    return f"{lead}, {year}"


def strip_markers(text: str) -> str:
    return ANY_MARKER.sub("", text)


def render_text(text: str, claims: dict[str, dict], references: dict[str, dict], style: str, numbers: dict[str, int]) -> str:
    def replace_claim(match: re.Match) -> str:
        claim = claims.get(match.group(1), {})
        keys = [key for key in claim.get("reference_keys", []) if key in references]
        if not keys or style == "none":
            return ""
        if style == "numeric":
            return "[" + ", ".join(str(numbers[key]) for key in keys if key in numbers) + "]"
        if style == "pandoc":
            return " " + "; ".join("[@" + key + "]" for key in keys)
        return "(" + "; ".join(citation_label(references[key]) for key in keys) + ")"

    rendered = CLAIM_MARKER.sub(replace_claim, text)
    rendered = GAP_MARKER.sub("", rendered)
    rendered = CONTRIBUTION_MARKER.sub("", rendered)
    rendered = re.sub(r"[ \t]{2,}", " ", rendered)
    rendered = re.sub(r"[ \t]+([.,;:!?，。；：！？])", r"\1", rendered)
    return rendered.strip()


def render_document(document: dict, claims: dict, references: dict, groups: dict, style: str, numbers: dict) -> str:
    lines: list[str] = []
    if not isinstance(document, dict):
        return ""
    title = norm(document.get("title"))
    if title:
        lines.extend([f"# {title}", ""])
    sections = document.get("sections", [])
    if not isinstance(sections, list):
        return ""
    for section in sections:
        if not isinstance(section, dict):
            continue
        heading = norm(section.get("heading"))
        if heading:
            lines.extend([("# " if not title else "## ") + heading, ""])
        previous_group = None
        section_paragraphs = section.get("paragraphs", [])
        if not isinstance(section_paragraphs, list):
            continue
        for paragraph in section_paragraphs:
            if not isinstance(paragraph, dict):
                continue
            group_id = paragraph.get("group_id") if isinstance(paragraph.get("group_id"), str) else None
            if paragraph.get("role") == "related_work" and group_id and group_id != previous_group:
                group = groups.get(group_id, {})
                label = norm(group.get("label"))
                if label:
                    lines.extend([("## " if not title else "### ") + label, ""])
            previous_group = group_id
            text = render_text(str(paragraph.get("text", "")), claims, references, style, numbers)
            if text:
                lines.extend([text, ""])
    return "\n".join(lines).strip() + "\n"


def render_document_object(document: dict, claims: dict, references: dict, groups: dict, style: str, numbers: dict) -> dict:
    """Retain the complete editable document tree while rendering clean prose."""
    if not isinstance(document, dict):
        return {"title": "", "sections": []}
    result = {"title": norm(document.get("title")), "sections": []}
    sections = document.get("sections", [])
    if not isinstance(sections, list):
        return result
    for section in sections:
        if not isinstance(section, dict):
            continue
        clean_section = {
            "id": section.get("id", "") if isinstance(section.get("id", ""), str) else "",
            "heading": norm(section.get("heading")),
            "paragraphs": [],
        }
        section_paragraphs = section.get("paragraphs", [])
        if not isinstance(section_paragraphs, list):
            result["sections"].append(clean_section)
            continue
        for paragraph in section_paragraphs:
            if not isinstance(paragraph, dict):
                continue
            clean_paragraph = {
                "id": paragraph.get("id", "") if isinstance(paragraph.get("id", ""), str) else "",
                "role": paragraph.get("role", "") if isinstance(paragraph.get("role", ""), str) else "",
                "text": render_text(str(paragraph.get("text", "")), claims, references, style, numbers),
            }
            if isinstance(paragraph.get("group_id"), str) and paragraph.get("group_id"):
                clean_paragraph["group_id"] = paragraph["group_id"]
            clean_section["paragraphs"].append(clean_paragraph)
        result["sections"].append(clean_section)
    return result


def readable_groups(groups: list[dict], claims: list[dict]) -> str:
    if not groups:
        return ""
    lines = ["# Related-work groups", ""]
    claim_map = {claim.get("id"): claim for claim in claims if isinstance(claim, dict)}
    for group in groups:
        lines.append(f"## {group.get('label') or group.get('id', 'Unnamed group')}")
        lines.append(f"- ID: {group.get('id', '')}")
        lines.append(f"- Organizing dimension: {group.get('organizing_dimension', '')}")
        lines.append(f"- Rationale: {group.get('rationale', '')}")
        lines.append("- Comparison dimensions: " + ", ".join(group.get("comparison_dimensions", [])))
        lines.append("- References: " + ", ".join(group.get("reference_keys", [])))
        for cid in group.get("claim_ids", []):
            claim = claim_map.get(cid, {})
            if claim.get("type") == "synthesis":
                lines.append(f"- Synthesis {cid}: {claim.get('statement', '')}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def readable_sources(sources: list[dict]) -> str:
    lines = []
    for source in sources:
        line = f"- {source.get('source_id', '')}: {source.get('path') or 'path not reported'}"
        line += f" (decision: {source.get('decision') or 'unresolved'}; access: {source.get('effective_access_scope') or 'unknown'})"
        if source.get("sha256"):
            line += f" SHA-256: {source['sha256']}"
        lines.append(line)
        if source.get("error"):
            lines.append(f"  Extraction note: {source['error']}")
    return "\n".join(lines) + ("\n" if lines else "")


def readable_coverage(coverage: dict) -> str:
    if not coverage:
        return ""
    lines = [f"Inventory denominator: {coverage.get('inventory_denominator', 0)}"]
    counts = coverage.get("decision_counts", {})
    if isinstance(counts, dict):
        lines.append("Decision counts: " + ", ".join(f"{key}={value}" for key, value in counts.items()))
    for key, label in (("cited_source_ids", "Cited sources"), ("uncited_cite_decisions", "Cite decisions without references"), ("excluded_source_ids", "Excluded sources"), ("unreadable_source_ids", "Unreadable sources")):
        values = coverage.get(key, [])
        lines.append(f"{label}: " + (", ".join(values) if values else "none"))
    return "\n".join(lines) + "\n"


def readable_audit(audit: dict) -> str:
    lines = ["# Audit", "", f"Errors: {len(audit.get('errors', []))}", f"Warnings: {len(audit.get('warnings', []))}"]
    for level in ("errors", "warnings"):
        for item in audit.get(level, []):
            location = f" at {item.get('location')}" if item.get("location") else ""
            lines.append(f"- {level[:-1].upper()} {item.get('code', '')}{location}: {item.get('message', '')}")
    checks = audit.get("checks", {})
    if checks:
        lines.extend(["", "## Checks"])
        for key, value in checks.items():
            if isinstance(value, list):
                value = ", ".join(map(str, value))
            lines.append(f"- {key}: {value}")
    return "\n".join(lines).strip() + "\n"


def evidence_map_markdown(claims: list[dict], gaps: list[dict], contributions: list[dict]) -> str:
    lines = ["# Claim–evidence map", "", "Exact excerpts and locators support auditability; they do not prove semantic adequacy.", ""]
    for claim in claims:
        lines.append(f"## {claim.get('id')} — {claim.get('type')}")
        lines.append(str(claim.get("statement", "")))
        evidence_items = claim.get("evidence", [])
        if not isinstance(evidence_items, list):
            evidence_items = []
        for evidence in evidence_items:
            if not isinstance(evidence, dict):
                continue
            locator = {k: v for k, v in evidence.items() if k not in {"quote", "resolved_lines"} and v not in (None, "")}
            lines.append(f"- `{json.dumps(locator, ensure_ascii=False)}`")
            lines.append(f"  > {evidence.get('quote', '')}")
        if claim.get("basis_claim_ids"):
            lines.append("- Basis claims: " + ", ".join(claim["basis_claim_ids"]))
        lines.append("")
    for gap in gaps:
        lines.append(f"## {gap.get('id')} — scoped gap")
        lines.append(str(gap.get("statement", "")))
        lines.append("- Basis claims: " + ", ".join(gap.get("basis_claim_ids", [])))
        lines.append("- Scope: " + str(gap.get("scope", "")))
        lines.append("")
    for contribution in contributions:
        lines.append(f"## {contribution.get('id')} — contribution alignment")
        lines.append(str(contribution.get("statement", "")))
        lines.append("- Evidence claims: " + ", ".join(contribution.get("evidence_claim_ids", [])))
        lines.append("- Sections/artifacts: " + ", ".join(contribution.get("section_refs", []) + contribution.get("artifact_refs", [])))
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def bibtex_escape(value: object) -> str:
    return str(value).replace("\\", "\\textbackslash{}").replace("{", "\\{").replace("}", "\\}")


def make_bibtex(references: list[dict]) -> str:
    chunks = []
    for ref in references:
        entry_type = ref.get("entry_type") or "misc"
        if not re.fullmatch(r"[a-zA-Z]+", str(entry_type)):
            entry_type = "misc"
        fields = []
        authors = ref.get("authors")
        if isinstance(authors, list) and authors:
            fields.append(("author", " and ".join(str(author) for author in authors)))
        for key in ("title", "year", "doi", "url"):
            if ref.get(key):
                fields.append((key, ref[key]))
        if ref.get("venue"):
            venue_field = "journal" if entry_type == "article" else "booktitle"
            fields.append((venue_field, ref["venue"]))
        body = ",\n".join(f"  {key} = {{{bibtex_escape(value)}}}" for key, value in fields)
        chunks.append(f"@{entry_type}{{{ref['key']},\n{body}\n}}")
    return "\n\n".join(chunks) + ("\n" if chunks else "")


def effective_scope(source: dict, decisions: dict[str, dict]) -> str:
    actual = source.get("extraction_status", "unknown")
    declared = decisions.get(source["id"], {}).get("access_scope")
    if not declared:
        return actual
    if not isinstance(declared, str):
        return actual
    # A model decision may narrow access (for example, full text -> abstract only),
    # but can never upgrade an unreadable/metadata-only file without register-text.
    if actual in {"unreadable", "needs_ocr", "metadata_only", "pending", "missing", "unknown"}:
        return actual
    if declared == "full_text" and actual not in {"full_text"}:
        return actual
    if declared == "ocr" and actual not in {"ocr", "full_text"}:
        return actual
    return declared


def depends_on_limitation(claim_id: str, claims: dict[str, dict], seen: set[str] | None = None) -> bool:
    if claim_id in (seen or set()):
        return False
    seen = set(seen or set()) | {claim_id}
    claim = claims.get(claim_id, {})
    if claim.get("type") == "external_limitation":
        return True
    return any(depends_on_limitation(base, claims, seen) for base in claim.get("basis_claim_ids", []))


def _heading_info(line: str) -> tuple[int, str] | None:
    raw = norm(line)
    if not raw:
        return None
    markdown = re.match(r"^(#{1,6})\s+(.+?)\s*$", raw)
    if markdown:
        return len(markdown.group(1)), markdown.group(2).rstrip(":")
    numbered = re.match(r"^(\d+(?:\.\d+)*)[.)]?\s+(.+?)\s*$", raw)
    if numbered and len(raw) <= 140:
        return 10 + numbered.group(1).count("."), numbered.group(2).rstrip(":")
    inline = re.match(r"^([A-Za-z][A-Za-z /-]{1,60})[.:]\s+(.+)$", raw)
    if inline:
        return 50, inline.group(1).strip()
    if len(raw) <= 100 and len(raw.split()) <= 12 and not re.search(r"[.!?。！？]$", raw) and not re.match(r"^(?:table|figure|fig\.?|表|图)\s*\w*\d+", raw, re.I):
        return 50, raw.rstrip(":")
    return None


def section_slice(text: str, section: object) -> str | None:
    target = norm(section).casefold().rstrip(":")
    if not target:
        return None
    target_without_number = re.sub(r"^\d+(?:\.\d+)*[.)]?\s+", "", target)
    lines = text.splitlines()
    headings = [(index, _heading_info(line)) for index, line in enumerate(lines)]
    for index, info in headings:
        if not info:
            continue
        level, heading = info
        normalized_heading = heading.casefold()
        heading_without_number = re.sub(r"^\d+(?:\.\d+)*[.)]?\s+", "", normalized_heading)
        if normalized_heading != target and heading_without_number != target_without_number:
            continue
        end = len(lines)
        for next_index, next_info in headings[index + 1:]:
            if next_info and next_info[0] <= level:
                end = next_index
                break
        return "\n".join(lines[index:end])
    return None


def table_block(text: str, label: object) -> str | None:
    target = norm(label).casefold()
    if not target:
        return None
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if target not in norm(line).casefold():
            continue
        end = min(len(lines), index + 100)
        for next_index in range(index + 1, end):
            info = _heading_info(lines[next_index])
            if info and info[0] < 50:
                end = next_index
                break
            if re.match(r"^(?:table|表)\s*\w*\d+", norm(lines[next_index]), re.I) and target not in norm(lines[next_index]).casefold():
                end = next_index
                break
        return "\n".join(lines[index:end])
    return None


def build_context(draft: dict, index: dict, work: Path, output: Path, case_id: object) -> tuple[dict, dict]:
    audit: dict = {"errors": [], "warnings": [], "checks": {}, "semantic_review_required": True}
    if not isinstance(draft, dict):
        add_issue(audit, "errors", "invalid_draft", "draft.json must contain one JSON object.")
        draft = draft_template()

    base_sources = list(index.get("sources", []))
    additional = draft.get("additional_sources", [])
    if additional:
        extra_map = unique_map(additional, "additional_sources", audit)
        existing_ids = {s.get("id") for s in base_sources}
        existing_paths = {s.get("relative_path") for s in base_sources}
        for identifier, source in extra_map.items():
            if identifier in existing_ids:
                add_issue(audit, "errors", "source_identity_collision", f"Additional source {identifier} collides with the independent inventory; the inventoried identity is preserved.")
                continue
            record = dict(source)
            record["id"] = identifier
            record.setdefault("relative_path", source.get("url") or source.get("original_path") or identifier)
            record.setdefault("role_hint", "additional_retrieved_source")
            record.setdefault("extraction_status", "metadata_only")
            if record["relative_path"] in existing_paths:
                add_issue(audit, "warnings", "duplicate_source_path", f"Additional source {identifier} duplicates an inventoried path.")
            base_sources.append(record)
            existing_ids.add(identifier)
    sources = {source["id"]: source for source in base_sources}

    decisions_list = draft.get("source_decisions", [])
    decisions = unique_map(decisions_list, "source_decisions", audit, id_key="source_id")
    target_ids = string_list(draft.get("target_source_ids", []), "target_source_ids", audit)
    for target in target_ids:
        if target not in sources:
            add_issue(audit, "errors", "unknown_target_source", f"Unknown target source {target}.")
    if not target_ids:
        add_issue(audit, "errors", "missing_target_source", "Declare the actual target/source paper(s) after reading their content; do not infer this from a domain label.")

    references = unique_map(draft.get("references", []), "references", audit, id_key="key")
    for key, ref in references.items():
        for required in ("title", "authors", "year", "venue"):
            if not ref.get(required):
                add_issue(audit, "errors", "missing_reference_metadata", f"Cited reference {key} lacks {required}.", f"references.{key}")
        reference_source = ref.get("source_id")
        if not isinstance(reference_source, str) or reference_source not in sources:
            add_issue(audit, "errors", "unknown_reference_source", f"Reference {key} has no valid source_id.", f"references.{key}")
        if not isinstance(ref.get("authors"), list) or any(not isinstance(author, str) or not norm(author) for author in ref.get("authors", [])):
            add_issue(audit, "errors", "invalid_authors", f"Reference {key}.authors must be an array of non-empty exact author strings.")

    claims = unique_map(draft.get("claims", []), "claims", audit)
    groups = unique_map(draft.get("related_work_groups", []), "related_work_groups", audit)
    gaps = unique_map(draft.get("gaps", []), "gaps", audit)
    contributions = unique_map(draft.get("contributions", []), "contributions", audit)
    if not claims:
        add_issue(audit, "errors", "empty_claim_inventory", "A paper-ready evidence-closed draft needs claim records; prose alone is insufficient.")
    if not references:
        add_issue(audit, "errors", "empty_reference_inventory", "No verified cited-work metadata was supplied.")
    if not groups:
        add_issue(audit, "errors", "empty_group_inventory", "Related work needs at least one explicitly justified methodological/problem group.")
    if not gaps:
        add_issue(audit, "errors", "empty_gap_inventory", "No scoped, limitation-derived research gap was supplied.")
    if not contributions:
        add_issue(audit, "errors", "empty_contribution_inventory", "No evidence-aligned contribution was supplied.")
    # Normalize every claim before synthesis inheritance, including forward references.
    for cid, claim in claims.items():
        claim["reference_keys"] = string_list(claim.get("reference_keys", []), f"claims.{cid}.reference_keys", audit)
        claim["basis_claim_ids"] = string_list(claim.get("basis_claim_ids", []), f"claims.{cid}.basis_claim_ids", audit)

    primary = draft.get("manuscript")
    primary_paragraphs = paragraphs(primary, audit, "manuscript")
    variants = draft.get("variants", {})
    if variants and not isinstance(variants, dict):
        add_issue(audit, "errors", "invalid_variants", "variants must be an object keyed by language/variant label.")
        variants = {}
    documents = {"manuscript": primary}
    variant_paragraphs: dict[str, list[dict]] = {}
    used_document_labels = {"manuscript"}
    for label, document in variants.items():
        safe_label = re.sub(r"[^A-Za-z0-9_-]", "_", str(label))
        if not safe_label or safe_label in used_document_labels:
            add_issue(audit, "errors", "variant_label_collision", f"Variant {label!r} is empty, reserved, or collides after filename sanitization.")
            continue
        used_document_labels.add(safe_label)
        documents[safe_label] = document
        variant_paragraphs[safe_label] = paragraphs(document, audit, f"variants.{label}")

    all_paragraphs = list(primary_paragraphs)
    for items in variant_paragraphs.values():
        all_paragraphs.extend(items)
    for paragraph in all_paragraphs:
        text = str(paragraph.get("text", ""))
        for marker_name, pattern, registry in (("claim", CLAIM_MARKER, claims), ("gap", GAP_MARKER, gaps), ("contribution", CONTRIBUTION_MARKER, contributions)):
            for identifier in pattern.findall(text):
                if identifier not in registry:
                    add_issue(audit, "errors", "orphan_marker", f"Unknown {marker_name} marker {identifier} would remove a citation/link during rendering.", paragraph["location"])
        for match in re.finditer(r"\[\[(?:claim|gap|contribution):[^\]]*\]\]", text):
            if not ANY_MARKER.fullmatch(match.group(0)):
                add_issue(audit, "errors", "malformed_marker", f"Malformed internal marker {match.group(0)!r}.", paragraph["location"])

    roles_present = {p.get("role") for p in primary_paragraphs if isinstance(p.get("role"), str) and norm(p.get("text"))}
    for role in sorted(ROLES):
        if role not in roles_present:
            add_issue(audit, "errors", "missing_component", f"The primary manuscript lacks a non-empty {role} paragraph.")
    for paragraph in primary_paragraphs:
        text = str(paragraph.get("text", ""))
        if paragraph.get("role") in ROLES and norm(text) and not CLAIM_MARKER.search(text) and paragraph.get("role") != "contributions":
            add_issue(audit, "warnings", "paragraph_without_claim", "A substantive paragraph has no claim marker; verify that it contains only transitions or proposals.", paragraph["location"])
        if NUMBER_RE.search(strip_markers(text)) and not CLAIM_MARKER.search(text):
            add_issue(audit, "errors", "unbound_number", "A paragraph contains a number without a claim–evidence marker.", paragraph["location"])

    evidence_total = 0
    evidence_locator_checked = 0
    evidence_locator_passed = 0
    for cid, claim in claims.items():
        location = f"claims.{cid}"
        ctype = claim.get("type")
        if not isinstance(ctype, str) or ctype not in CLAIM_TYPES:
            add_issue(audit, "errors", "invalid_claim_type", f"Claim {cid} has invalid type {ctype!r}.", location)
            ctype = None
        if not norm(claim.get("statement")):
            add_issue(audit, "errors", "empty_claim", f"Claim {cid} has no statement.", location)
        locations = marker_locations(primary_paragraphs, CLAIM_MARKER, cid)
        if not locations:
            add_issue(audit, "errors", "unused_claim", f"Claim {cid} is not bound to a primary-manuscript clause.", location)
        elif not any(norm(claim.get("statement")) in norm(strip_markers(p.get("text", ""))) for p in locations):
            add_issue(audit, "errors", "claim_text_mismatch", f"Claim {cid}.statement is not an exact clause in its marked paragraph.", location)
        ref_keys = string_list(claim.get("reference_keys", []), f"{location}.reference_keys", audit)
        claim["reference_keys"] = ref_keys
        for key in ref_keys:
            if key not in references:
                add_issue(audit, "errors", "unknown_citation", f"Claim {cid} cites undefined reference {key}.", location)
        if ctype in {"external_fact", "external_limitation"} and not ref_keys:
            add_issue(audit, "errors", "uncited_external_claim", f"External claim {cid} needs an adjacent citation.", location)
        if claim.get("support") == "inference" and not (norm(claim.get("scope")) and norm(claim.get("qualifier"))):
            add_issue(audit, "errors", "unqualified_inference", f"Inferred claim {cid} needs explicit scope and qualifier.", location)
        basis = string_list(claim.get("basis_claim_ids", []), f"{location}.basis_claim_ids", audit)
        claim["basis_claim_ids"] = basis
        if ctype == "synthesis":
            if len(set(basis)) < 2:
                add_issue(audit, "errors", "weak_synthesis", f"Synthesis {cid} needs at least two distinct basis claims.", location)
            else:
                inherited = []
                for base in basis:
                    if base not in claims:
                        add_issue(audit, "errors", "unknown_basis_claim", f"Synthesis {cid} uses unknown basis claim {base}.", location)
                    else:
                        inherited.extend(claims[base].get("reference_keys", []))
                claim["reference_keys"] = list(dict.fromkeys(inherited + ref_keys))
        evidence = claim.get("evidence", [])
        if ctype in {"external_fact", "external_limitation", "target_method", "target_result"} and not evidence:
            add_issue(audit, "errors", "missing_evidence", f"Claim {cid} requires direct source evidence.", location)
        if ctype == "target_result" and not target_ids:
            add_issue(audit, "errors", "undefined_target", f"Target result {cid} cannot be checked until target_source_ids is set.", location)
        if not isinstance(evidence, list):
            evidence = []
            add_issue(audit, "errors", "invalid_evidence", f"Claim {cid}.evidence must be an array.", location)
        for ei, item in enumerate(evidence):
            eloc = f"{location}.evidence[{ei}]"
            evidence_total += 1
            if not isinstance(item, dict):
                add_issue(audit, "errors", "invalid_evidence_record", f"{eloc} must be an object.", eloc)
                continue
            item_error_start = len(audit["errors"])
            source_id = item.get("source_id")
            source = sources.get(source_id) if isinstance(source_id, str) else None
            if not source:
                add_issue(audit, "errors", "unknown_evidence_source", f"Claim {cid} uses unknown source {source_id}.", eloc)
                continue
            decision_name = decisions.get(source_id, {}).get("decision")
            if isinstance(decision_name, str) and decision_name in {"exclude", "unreadable", "instruction"}:
                add_issue(audit, "errors", "evidence_decision_conflict", f"Claim {cid} uses source {source_id}, which is marked {decision_name}.", eloc)
            quote = norm(item.get("quote"))
            if len(quote) < 12:
                add_issue(audit, "errors", "insufficient_excerpt", f"Claim {cid} needs a verbatim excerpt of at least 12 normalized characters.", eloc)
                continue
            if len(quote) > 1500:
                add_issue(audit, "warnings", "nonminimal_excerpt", f"Claim {cid} excerpt exceeds 1500 characters; retain the shortest sufficient passage.", eloc)
            scope = effective_scope(source, decisions)
            if scope in {"metadata_only", "unreadable", "missing", "needs_ocr", "pending"}:
                add_issue(audit, "errors", "source_not_readable", f"Claim {cid} cannot use {source_id} with extraction status {scope}.", eloc)
                continue
            if scope == "abstract_only" and (ctype == "target_result" or NUMBER_RE.search(str(claim.get("statement", "")))):
                add_issue(audit, "errors", "abstract_overclaim", f"Abstract-only source {source_id} cannot support precise/result claim {cid}.", eloc)
            if ctype in {"target_method", "target_result"} and source_id not in target_ids:
                add_issue(audit, "errors", "wrong_target_source", f"Target claim {cid} must use a declared target source, not {source_id}.", eloc)
            if ctype in {"external_fact", "external_limitation"} and ref_keys:
                cited_source_ids_for_claim = {references[key].get("source_id") for key in ref_keys if key in references and isinstance(references[key].get("source_id"), str)}
                if cited_source_ids_for_claim and source_id not in cited_source_ids_for_claim:
                    add_issue(audit, "errors", "citation_evidence_source_mismatch", f"Evidence for {cid} comes from {source_id}, outside the source identities bound to its citation(s).", eloc)
            page = item.get("page")
            available_pages = source.get("page_files", [])
            if available_pages:
                if not isinstance(page, int):
                    add_issue(audit, "errors", "missing_pdf_page", f"PDF evidence for {cid} requires a physical page number.", eloc)
                    haystack = ""
                else:
                    haystack = page_text(source, work, page)
                    if not haystack:
                        add_issue(audit, "errors", "invalid_pdf_page", f"Page {page} does not exist for {source_id}.", eloc)
            else:
                haystack = source_text(source, work)
            if not haystack:
                add_issue(audit, "errors", "missing_evidence_text", f"No actual extracted text is available for {source_id} at the declared locator; the excerpt was not accepted.", eloc)
            else:
                evidence_locator_checked += 1
                if quote not in norm(haystack):
                    add_issue(audit, "errors", "excerpt_locator_mismatch", f"Excerpt for {cid} was not found at the declared locator in {source_id}.", eloc)
            lines = parse_lines(item.get("lines"))
            if item.get("lines") not in (None, "") and lines is None:
                add_issue(audit, "errors", "invalid_line_locator", f"Invalid line range for {cid}; use N or N-M.", eloc)
            elif lines and haystack:
                all_lines = haystack.splitlines()
                if lines[1] > len(all_lines) or quote not in norm("\n".join(all_lines[lines[0] - 1:lines[1]])):
                    add_issue(audit, "errors", "line_locator_mismatch", f"Excerpt for {cid} is not within lines {lines[0]}-{lines[1]} of {source_id}.", eloc)
            full_source_text = source_text(source, work)
            if item.get("section"):
                section_content = section_slice(full_source_text, item.get("section"))
                if section_content is None:
                    add_issue(audit, "errors", "section_locator_mismatch", f"Declared section {item.get('section')!r} was not found as an actual heading in {source_id}.", eloc)
                elif quote not in norm(section_content):
                    add_issue(audit, "errors", "section_evidence_mismatch", f"Excerpt for {cid} is outside the declared section {item.get('section')!r}.", eloc)
            numeric_claim = bool(NUMBER_RE.search(str(claim.get("statement", ""))))
            table_mention = re.search(r"\b(?:table|tab\.?|表)\s*[A-Za-z]?\d+", quote + " " + str(claim.get("statement", "")), re.I)
            if numeric_claim and table_mention and not all(norm(item.get(key)) for key in ("table", "row", "column")):
                add_issue(audit, "errors", "missing_table_coordinates", f"Numeric table-linked evidence for {cid} requires table, row, and column context.", eloc)
            if item.get("table"):
                if numeric_claim and not (norm(item.get("row")) and norm(item.get("column"))):
                    add_issue(audit, "errors", "missing_table_coordinates", f"Numeric table evidence for {cid} requires row and column context.", eloc)
                block = table_block(full_source_text, item.get("table"))
                if block is None:
                    add_issue(audit, "errors", "table_locator_mismatch", f"Declared table {item.get('table')!r} was not found in {source_id}.", eloc)
                else:
                    for locator_key in ("row", "column"):
                        locator_value = norm(item.get(locator_key))
                        if locator_value and locator_value.casefold() not in norm(block).casefold():
                            add_issue(audit, "errors", "table_locator_mismatch", f"Declared {locator_key} {locator_value!r} was not found within {item.get('table')!r}.", eloc)
            if haystack and len(audit["errors"]) == item_error_start:
                evidence_locator_passed += 1
            if not available_pages and not item.get("lines") and not item.get("section"):
                matches = [n for n, line in enumerate(source_text(source, work).splitlines(), 1) if quote in norm(line)]
                if matches:
                    item["resolved_lines"] = matches
                else:
                    add_issue(audit, "warnings", "coarse_text_locator", f"Evidence for {cid} has a quote but no section/line locator; add one when available.", eloc)
        claim["evidence"] = [item for item in evidence if isinstance(item, dict)]

        # These are review cues, not hard failures: equivalent notation, derived values,
        # and legitimately shared citations cannot be settled by token adjacency alone.
        if ctype in {"external_fact", "external_limitation", "target_method", "target_result"} and claim.get("support") != "inference":
            statement_numbers = numeric_token_keys(claim.get("statement", ""))
            if statement_numbers:
                remaining_numbers = numeric_token_keys(" ".join(norm(item.get("quote")) for item in claim["evidence"]))
                metadata_years = {
                    key
                    for ref_key in ref_keys if ref_key in references
                    for key in numeric_token_keys(references[ref_key].get("year", ""))
                }
                missing_numbers = []
                for token in statement_numbers:
                    if token in metadata_years:
                        continue
                    if token in remaining_numbers:
                        remaining_numbers.remove(token)
                    else:
                        missing_numbers.append(str(token[0]) + token[1])
                if missing_numbers:
                    add_issue(audit, "warnings", "numeric_evidence_review", f"Claim {cid} has numeric value(s) not textually matched in its evidence after numeric normalization: {missing_numbers}; verify units/derivation without deleting valid prose automatically.", location)
        if ctype in {"external_fact", "external_limitation"} and len(ref_keys) > 1:
            evidence_source_ids = {item.get("source_id") for item in claim["evidence"] if item.get("source_id") in sources}
            review_keys = []
            for key in ref_keys:
                cited_source = references.get(key, {}).get("source_id")
                if isinstance(cited_source, str) and cited_source and cited_source not in evidence_source_ids:
                    review_keys.append(key)
            if review_keys:
                add_issue(audit, "warnings", "citation_evidence_scope_review", f"Claim {cid} has multi-source citations without separate excerpts for {review_keys}; review whether each source supports the clause.", location)

    for gid, group in groups.items():
        gloc = f"related_work_groups.{gid}"
        if not norm(group.get("label")) or not norm(group.get("rationale")):
            add_issue(audit, "errors", "ungrounded_group", f"Group {gid} needs a label and organizing rationale.", gloc)
        comparison_dimensions = string_list(group.get("comparison_dimensions", []), f"{gloc}.comparison_dimensions", audit)
        group["comparison_dimensions"] = comparison_dimensions
        if len(comparison_dimensions) < 2:
            add_issue(audit, "errors", "insufficient_comparison_dimensions", f"Group {gid} needs at least two shared comparison dimensions.", gloc)
        ref_keys = string_list(group.get("reference_keys", []), f"{gloc}.reference_keys", audit)
        claim_ids = string_list(group.get("claim_ids", []), f"{gloc}.claim_ids", audit)
        group["reference_keys"] = ref_keys
        group["claim_ids"] = claim_ids
        for key in ref_keys:
            if key not in references:
                add_issue(audit, "errors", "unknown_group_reference", f"Group {gid} uses undefined reference {key}.", gloc)
        group_claims = [claims[cid] for cid in claim_ids if cid in claims]
        for cid in claim_ids:
            if cid not in claims:
                add_issue(audit, "errors", "unknown_group_claim", f"Group {gid} uses undefined claim {cid}.", gloc)
        if len(ref_keys) >= 2 and not any(c.get("type") == "synthesis" and len(c.get("basis_claim_ids", [])) >= 2 for c in group_claims):
            add_issue(audit, "errors", "summary_without_comparison", f"Group {gid} covers multiple works but lacks a multi-claim synthesis/comparison.", gloc)
        if len(ref_keys) >= 2:
            valid_cross_work_synthesis = False
            for candidate in group_claims:
                if candidate.get("type") != "synthesis":
                    continue
                basis_ids = candidate.get("basis_claim_ids", [])
                if len(set(basis_ids)) < 2 or not set(basis_ids).issubset(set(claim_ids)):
                    continue
                basis_references = {
                    key
                    for base in basis_ids if base in claims
                    for key in claims[base].get("reference_keys", [])
                }
                if len(basis_references) >= 2 and basis_references.issubset(set(ref_keys)):
                    valid_cross_work_synthesis = True
                    break
            if not valid_cross_work_synthesis:
                add_issue(audit, "errors", "group_synthesis_scope", f"Group {gid} needs an in-group synthesis whose basis claims cover at least two cited works.", gloc)
        if len(ref_keys) < 2:
            add_issue(audit, "warnings", "single_work_group", f"Group {gid} contains one work; do not imply a cross-work consensus.", gloc)
        if not any(p.get("group_id") == gid and norm(p.get("text")) for p in primary_paragraphs):
            add_issue(audit, "errors", "unwritten_group", f"Group {gid} is not used by a non-empty related-work paragraph.", gloc)

    for gid, gap in gaps.items():
        gloc = f"gaps.{gid}"
        if not norm(gap.get("statement")) or not norm(gap.get("scope")) or not norm(gap.get("importance")):
            add_issue(audit, "errors", "underspecified_gap", f"Gap {gid} needs statement, scope, and importance.", gloc)
        basis = string_list(gap.get("basis_claim_ids", []), f"{gloc}.basis_claim_ids", audit)
        addressed = string_list(gap.get("addressed_by_contribution_ids", []), f"{gloc}.addressed_by_contribution_ids", audit)
        gap["basis_claim_ids"] = basis
        gap["addressed_by_contribution_ids"] = addressed
        if not basis or not any(depends_on_limitation(base, claims) for base in basis if base in claims):
            add_issue(audit, "errors", "gap_without_limitation", f"Gap {gid} must descend from at least one documented external limitation.", gloc)
        if not addressed:
            add_issue(audit, "errors", "unaddressed_gap", f"Gap {gid} must name at least one contribution that addresses it.", gloc)
        for base in basis:
            if base not in claims:
                add_issue(audit, "errors", "unknown_gap_basis", f"Gap {gid} uses unknown basis claim {base}.", gloc)
        if GLOBAL_NOVELTY_RE.search(str(gap.get("statement", ""))):
            add_issue(audit, "errors", "global_novelty_overclaim", f"Gap {gid} makes a global novelty claim that a finite supplied corpus cannot establish.", gloc)
        locations = marker_locations(primary_paragraphs, GAP_MARKER, gid)
        if not locations:
            add_issue(audit, "errors", "unwritten_gap", f"Gap {gid} is not marked in the primary manuscript.", gloc)
        elif not any(norm(gap.get("statement")) in norm(strip_markers(p.get("text", ""))) for p in locations):
            add_issue(audit, "errors", "gap_text_mismatch", f"Gap {gid}.statement is not an exact clause in its marked paragraph.", gloc)
        for kid in addressed:
            if kid not in contributions:
                add_issue(audit, "errors", "unknown_gap_contribution", f"Gap {gid} names unknown contribution {kid}.", gloc)

    for kid, contribution in contributions.items():
        kloc = f"contributions.{kid}"
        if not norm(contribution.get("statement")) or not norm(contribution.get("scope")):
            add_issue(audit, "errors", "underspecified_contribution", f"Contribution {kid} needs a statement and scope.", kloc)
        section_refs = string_list(contribution.get("section_refs", []), f"{kloc}.section_refs", audit)
        evidence_ids = string_list(contribution.get("evidence_claim_ids", []), f"{kloc}.evidence_claim_ids", audit)
        gap_ids = string_list(contribution.get("gap_ids", []), f"{kloc}.gap_ids", audit)
        artifact_refs = string_list(contribution.get("artifact_refs", []), f"{kloc}.artifact_refs", audit)
        contribution["section_refs"] = section_refs
        contribution["evidence_claim_ids"] = evidence_ids
        contribution["gap_ids"] = gap_ids
        contribution["artifact_refs"] = artifact_refs
        if not section_refs:
            add_issue(audit, "errors", "unmapped_contribution", f"Contribution {kid} needs actual target-paper section references.", kloc)
        target_texts = [source_text(sources[target], work) for target in target_ids if target in sources]
        for section_ref in section_refs:
            if not any(section_slice(text, section_ref) is not None for text in target_texts):
                add_issue(audit, "errors", "unknown_contribution_section", f"Contribution {kid} section reference {section_ref!r} was not found in declared target sources.", kloc)
        for artifact_ref in artifact_refs:
            if not any(norm(artifact_ref).casefold() in norm(text).casefold() for text in target_texts):
                add_issue(audit, "errors", "unknown_contribution_artifact", f"Contribution {kid} artifact reference {artifact_ref!r} was not found in declared target sources.", kloc)
        if not evidence_ids:
            add_issue(audit, "errors", "contribution_without_evidence", f"Contribution {kid} needs target evidence claims.", kloc)
        for cid in evidence_ids:
            if cid not in claims:
                add_issue(audit, "errors", "unknown_contribution_claim", f"Contribution {kid} uses unknown claim {cid}.", kloc)
        kind = contribution.get("kind", "method")
        if not isinstance(kind, str) or kind not in {"method", "empirical", "theoretical", "dataset", "resource", "analysis"}:
            add_issue(audit, "errors", "invalid_contribution_kind", f"Contribution {kid} has invalid kind {kind!r}.", kloc)
            kind = "method"
            contribution["kind"] = kind
        allowed_claims = {"target_result"} if kind == "empirical" else {"target_method", "target_result"}
        if evidence_ids and not any(cid in claims and claims[cid].get("type") in allowed_claims for cid in evidence_ids):
            add_issue(audit, "errors", "contribution_evidence_type", f"Contribution {kid} ({kind}) lacks an appropriate target evidence claim.", kloc)
        statement = str(contribution.get("statement", ""))
        if kind == "empirical" and (NUMBER_RE.search(statement) or COMPARATIVE_RE.search(statement)):
            precise = [claims[cid] for cid in evidence_ids if cid in claims and claims[cid].get("type") == "target_result"]
            if not precise:
                add_issue(audit, "errors", "unsupported_empirical_strength", f"Empirical contribution {kid} needs a direct target_result, not a method proposal.", kloc)
        for gid in gap_ids:
            if gid not in gaps:
                add_issue(audit, "errors", "unknown_contribution_gap", f"Contribution {kid} names unknown gap {gid}.", kloc)
        locations = marker_locations(primary_paragraphs, CONTRIBUTION_MARKER, kid)
        if not locations:
            add_issue(audit, "errors", "unwritten_contribution", f"Contribution {kid} is not marked in the primary manuscript.", kloc)
        elif not any(norm(contribution.get("statement")) in norm(strip_markers(p.get("text", ""))) for p in locations):
            add_issue(audit, "errors", "contribution_text_mismatch", f"Contribution {kid}.statement is not an exact clause in its marked paragraph.", kloc)

    # Reciprocal links make the gap-to-response chain auditable in both directions.
    for gid, gap in gaps.items():
        for kid in gap.get("addressed_by_contribution_ids", []):
            if kid in contributions and gid not in contributions[kid].get("gap_ids", []):
                add_issue(audit, "errors", "gap_contribution_link_mismatch", f"Gap {gid} names {kid}, but that contribution does not link back to the gap.")
    for kid, contribution in contributions.items():
        for gid in contribution.get("gap_ids", []):
            if gid in gaps and kid not in gaps[gid].get("addressed_by_contribution_ids", []):
                add_issue(audit, "errors", "gap_contribution_link_mismatch", f"Contribution {kid} names {gid}, but that gap does not link back to the contribution.")

    for paragraph in primary_paragraphs:
        if paragraph.get("role") == "related_work" and paragraph.get("group_id") and paragraph.get("group_id") not in groups:
            add_issue(audit, "errors", "unknown_paragraph_group", f"Paragraph {paragraph.get('id')} uses unknown group {paragraph.get('group_id')}.", paragraph["location"])

    allowed_decisions = {"cite", "exclude", "target", "instruction", "unreadable"}
    for sid, source in sources.items():
        if source.get("role_hint") == "instructions" and sid not in decisions:
            decisions[sid] = {"source_id": sid, "decision": "instruction", "reason": "Task instructions, not scientific evidence."}
        decision = decisions.get(sid)
        if not decision:
            add_issue(audit, "errors", "missing_source_decision", f"Independent source inventory item {sid} lacks a cite/exclude/target/unreadable decision.", f"source_decisions.{sid}")
            continue
        decision_name = decision.get("decision")
        if not isinstance(decision_name, str) or decision_name not in allowed_decisions:
            add_issue(audit, "errors", "invalid_source_decision", f"Source {sid} has invalid decision {decision_name!r}.")
        if decision_name in {"exclude", "unreadable"} and not norm(decision.get("reason")):
            add_issue(audit, "errors", "missing_exclusion_reason", f"Source {sid} needs a reason for exclusion/unreadability.")
        if decision_name == "cite":
            if not any(ref.get("source_id") == sid for ref in references.values()) and sid not in target_ids:
                add_issue(audit, "errors", "cite_decision_without_reference", f"Source {sid} is marked cite but has no reference/target role.")
        access_scope = decision.get("access_scope")
        if access_scope is not None and (not isinstance(access_scope, str) or access_scope not in ("", "full_text", "abstract_only", "metadata_only", "ocr", "unreadable", "missing", "needs_ocr")):
            add_issue(audit, "errors", "invalid_access_scope", f"Source {sid} has invalid access_scope.")
        if access_scope in {"full_text", "ocr"} and source.get("extraction_status") in {"unreadable", "needs_ocr", "metadata_only", "pending", "missing"}:
            add_issue(audit, "errors", "illegal_access_upgrade", f"Source {sid} cannot be upgraded from {source.get('extraction_status')} by declaration; register actual extracted text first.")
    for sid in decisions:
        if sid not in sources:
            add_issue(audit, "errors", "unknown_source_decision", f"Source decision names unknown source {sid}.")
    for target in target_ids:
        target_decision = decisions.get(target, {}).get("decision")
        if target in decisions and (not isinstance(target_decision, str) or target_decision not in {"target", "cite"}):
            add_issue(audit, "errors", "target_decision_conflict", f"Target source {target} must have decision target or cite.")
    for key, ref in references.items():
        sid = ref.get("source_id")
        decision_name = decisions.get(sid, {}).get("decision") if isinstance(sid, str) else None
        if isinstance(decision_name, str) and decision_name in {"exclude", "unreadable", "instruction"}:
            add_issue(audit, "errors", "citation_decision_conflict", f"Reference {key} cites source {sid}, which is marked {decision_name}.")

    mode = draft.get("mode", "generate")
    if not isinstance(mode, str):
        add_issue(audit, "errors", "invalid_mode", "mode must be a string such as generate or revise.")
        mode = "generate"
    changes = draft.get("changes", [])
    if not isinstance(changes, list):
        changes = []
        add_issue(audit, "errors", "invalid_changes", "changes must be an array.")
    if any(not isinstance(item, dict) for item in changes):
        add_issue(audit, "errors", "invalid_change_record", "Every change record must be an object.")
        changes = [item for item in changes if isinstance(item, dict)]
    if mode in {"revise", "revision", "edit", "rewrite"}:
        substantive = [c for c in changes if isinstance(c, dict) and norm(c.get("before")) and norm(c.get("after"))]
        if not substantive:
            add_issue(audit, "errors", "missing_revision_diff", "Revision mode requires actual before/after change records.")
    if not changes:
        changes = [{"type": "generated", "before": "", "after": "Draft manuscript and evidence map created from the supplied materials.", "reason": "Initial composition."}]

    uncertainties = draft.get("uncertainties", [])
    if not isinstance(uncertainties, list):
        uncertainties = []
        add_issue(audit, "errors", "invalid_uncertainties", "uncertainties must be an array.")
    if any(not isinstance(item, dict) for item in uncertainties):
        add_issue(audit, "errors", "invalid_uncertainty_record", "Every uncertainty record must be an object.")
        uncertainties = [item for item in uncertainties if isinstance(item, dict)]

    style = draft.get("citation_style", "numeric")
    if not isinstance(style, str) or style not in {"numeric", "author-year", "pandoc", "none"}:
        add_issue(audit, "errors", "invalid_citation_style", f"Unsupported citation_style {style!r}.")
        style = "numeric"

    # Citation numbers are stable: first appearance in the primary manuscript, then variants, then key order.
    numbers: dict[str, int] = {}
    for doc in documents.values():
        if not isinstance(doc, dict) or not isinstance(doc.get("sections"), list):
            continue
        for section in doc.get("sections", []):
            if not isinstance(section, dict) or not isinstance(section.get("paragraphs"), list):
                continue
            for paragraph in section.get("paragraphs", []):
                if not isinstance(paragraph, dict):
                    continue
                for cid in CLAIM_MARKER.findall(str(paragraph.get("text", ""))):
                    for key in claims.get(cid, {}).get("reference_keys", []):
                        if key in references and key not in numbers:
                            numbers[key] = len(numbers) + 1
    for key in sorted(references):
        if key not in numbers:
            add_issue(audit, "warnings", "uncited_reference", f"Reference {key} is declared but never cited; it is omitted from the rendered reference list.")
    rendered = {label: render_document(doc, claims, references, groups, style, numbers) for label, doc in documents.items() if isinstance(doc, dict)}
    structured_rendered = {label: render_document_object(doc, claims, references, groups, style, numbers) for label, doc in documents.items() if isinstance(doc, dict)}
    for label, text in rendered.items():
        if ANY_MARKER.search(text):
            add_issue(audit, "errors", "unresolved_marker", f"Rendered document {label} still contains an internal marker.")

    # For parallel variants, compare numeric tokens before citation rendering.
    primary_numbers = sorted(NUMBER_RE.findall(strip_markers(json.dumps(primary, ensure_ascii=False))))
    for label, doc in variants.items():
        other_numbers = sorted(NUMBER_RE.findall(strip_markers(json.dumps(doc, ensure_ascii=False))))
        if primary_numbers != other_numbers:
            add_issue(audit, "warnings", "bilingual_number_parity", f"Numeric tokens differ between primary manuscript and variant {label}; inspect semantic parity.")

    used_keys = set(numbers)
    cited_references = [dict(references[key], citation_number=numbers[key] if style == "numeric" else None) for key in sorted(used_keys, key=lambda k: numbers[k])]
    source_public = [public_source(source, decisions) for source in sources.values()]
    cited_source_ids = sorted({ref.get("source_id") for ref in references.values() if isinstance(ref.get("source_id"), str) and ref.get("source_id")})
    uncited = [sid for sid, source in sources.items() if decisions.get(sid, {}).get("decision") == "cite" and sid not in cited_source_ids and sid not in target_ids]
    coverage = {
        "inventory_denominator": len(sources),
        "decision_counts": {name: sum(1 for d in decisions.values() if d.get("decision") == name) for name in sorted(allowed_decisions)},
        "cited_source_ids": cited_source_ids,
        "uncited_cite_decisions": uncited,
        "excluded_source_ids": sorted(sid for sid, d in decisions.items() if d.get("decision") == "exclude"),
        "unreadable_source_ids": sorted(sid for sid, d in decisions.items() if d.get("decision") == "unreadable"),
    }
    for error in audit["errors"][:30]:
        uncertainties.append({"kind": "validation", "message": error["message"], "location": error.get("location", "")})

    intro_parts = []
    related_parts = []
    background_parts = []
    gap_parts = []
    contribution_parts = []
    for paragraph in primary_paragraphs:
        text = render_text(str(paragraph.get("text", "")), claims, references, style, numbers)
        if paragraph.get("section_id") == "introduction" or paragraph.get("role") in {"background", "gap", "contributions"}:
            intro_parts.append(text)
        if paragraph.get("role") == "related_work" or paragraph.get("section_id") == "related_work":
            related_parts.append(text)
        if paragraph.get("role") == "background":
            background_parts.append(text)
        if paragraph.get("role") == "gap":
            gap_parts.append(text)
        if paragraph.get("role") == "contributions":
            contribution_parts.append(text)

    overrides = draft.get("result_overrides", {})
    if not isinstance(overrides, dict):
        add_issue(audit, "errors", "invalid_result_overrides", "result_overrides must be an object keyed by actual output_contract fields.")
        overrides = {}
    context = {
        "case_id": case_id,
        "status": "complete" if not audit["errors"] else "partial",
        "mode": mode,
        "language": draft.get("language", "") if isinstance(draft.get("language", ""), str) else "",
        "citation_style": style,
        "title": primary.get("title", "") if isinstance(primary, dict) else "",
        "manuscript": rendered.get("manuscript", ""),
        "variants": rendered,
        "structured_manuscript": structured_rendered.get("manuscript", {"title": "", "sections": []}),
        "structured_variants": structured_rendered,
        "introduction": "\n\n".join(part for part in intro_parts if part),
        "related_work": "\n\n".join(part for part in related_parts if part),
        "background": "\n\n".join(part for part in background_parts if part),
        "gap_text": "\n\n".join(part for part in gap_parts if part),
        "contribution_text": "\n\n".join(part for part in contribution_parts if part),
        "claims": list(claims.values()),
        "references": cited_references,
        "all_references": list(references.values()),
        "groups": list(groups.values()),
        "gaps": list(gaps.values()),
        "contributions": list(contributions.values()),
        "sources": source_public,
        "coverage": coverage,
        "changes": changes,
        "uncertainties": uncertainties,
        "audit": audit,
        "result_overrides": overrides,
        "artifact_paths": [],
        "workbench_version": VERSION,
    }
    audit["checks"] = {
        "source_inventory_count": len(sources),
        "claim_count": len(claims),
        "cited_reference_count": len(cited_references),
        "related_work_group_count": len(groups),
        "gap_count": len(gaps),
        "contribution_count": len(contributions),
        "roles_present": sorted(roles_present),
        "all_source_ids_have_decisions": all(source["id"] in decisions for source in sources.values()),
        "evidence_records": evidence_total,
        "evidence_locators_checked": evidence_locator_checked,
        "evidence_records_without_new_error": evidence_locator_passed,
        "exact_excerpt_and_locator_checks_performed": evidence_total > 0 and evidence_locator_checked == evidence_total,
        "semantic_correctness_proven": False,
    }
    return context, audit


def canonical_kind(key: str) -> str | None:
    name = field_norm(key)
    if name in {"caseid", "inputid"}:
        return "case_id"
    if name in {"status", "runstatus", "completionstatus"}:
        return "status"
    if "bibtex" in name:
        return "bibtex"
    if name in {"variants", "manuscriptvariants", "manuscripts", "bilingualmanuscripts"}:
        return "variants"
    if name in {"manuscript", "draft", "revisedtext", "maintext", "mainresult", "content", "text", "answer", "outputtext", "introductionrelatedwork"} or "manuscript" in name:
        return "manuscript"
    if "introduction" in name:
        return "introduction"
    if "relatedwork" in name and not any(x in name for x in ("group", "evidence", "map")):
        return "related_work"
    if name in {"background", "researchbackground"}:
        return "background"
    if name in {"gaptext", "researchgaptext"}:
        return "gap_text"
    if name in {"contributiontext"}:
        return "contribution_text"
    if any(x in name for x in ("evidence", "claimsource", "factsource", "provenance")):
        return "evidence"
    if "group" in name or "taxonomy" in name:
        return "groups"
    if "gap" in name:
        return "gaps"
    if "contribution" in name:
        return "contributions"
    if any(x in name for x in ("uncertaint", "limitation", "humanconfirm", "materialgap", "warning")):
        return "uncertainties"
    if any(x in name for x in ("change", "revisionhistory", "modification", "diffrecord")):
        return "changes"
    if any(x in name for x in ("artifact", "outputfile", "deliverable", "files")):
        return "artifacts"
    if "reference" in name or "citation" in name or "bibliography" in name:
        if "style" in name:
            return "citation_style"
        if "count" in name:
            return "reference_count"
        return "references"
    if "source" in name:
        if "count" in name:
            return "source_count"
        return "sources"
    if any(x in name for x in ("audit", "verification", "selfcheck")):
        return "audit"
    if "coverage" in name:
        return "coverage"
    if "language" in name:
        return "language"
    if name == "title":
        return "title"
    if name == "mode":
        return "mode"
    if "claim" in name and "count" in name:
        return "claim_count"
    if name in {"iscomplete", "completed", "success"}:
        return "is_complete"
    if name in {"workbenchversion", "skillversion"}:
        return "workbench_version"
    return None


def artifact_for_kind(kind: str, context: dict) -> str:
    return {
        "manuscript": "manuscript.md",
        "introduction": "manuscript.md",
        "related_work": "manuscript.md",
        "evidence": "evidence_map.json",
        "references": "references.bib",
        "bibtex": "references.bib",
        "sources": "sources.json",
        "groups": "evidence_map.json",
        "gaps": "evidence_map.json",
        "contributions": "evidence_map.json",
        "changes": "changes.json",
        "uncertainties": "uncertainties.json",
        "audit": "audit.json",
        "coverage": "evidence_map.json",
    }.get(kind, "manuscript.md")


def adapt_value(value: object, spec: object, key: str, kind: str | None, context: dict) -> object:
    expected = infer_type(spec)
    if ("path" in field_norm(key) or "file" in field_norm(key)) and kind:
        value = artifact_for_kind(kind, context)
    if expected == "string":
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        if kind == "references" and isinstance(value, list):
            return "\n".join(formatted_reference(item) for item in value)
        if kind == "evidence" and isinstance(value, list):
            return evidence_map_markdown(value, [], []) if value else ""
        if kind == "groups" and isinstance(value, list):
            return readable_groups(value, context["claims"])
        if kind == "sources" and isinstance(value, list):
            return readable_sources(value)
        if kind == "gaps" and isinstance(value, list):
            return "\n".join(str(item.get("statement", "")) for item in value)
        if kind == "contributions" and isinstance(value, list):
            return "\n".join(str(item.get("statement", "")) for item in value)
        if kind == "uncertainties" and isinstance(value, list):
            return "\n".join(str(item.get("message", item)) for item in value)
        if kind == "changes" and isinstance(value, list):
            return "\n".join(str(item.get("reason", item)) for item in value)
        if kind == "artifacts" and isinstance(value, list):
            return "\n".join(f"{item.get('path', '')} ({item.get('bytes', 0)} bytes)" if isinstance(item, dict) else str(item) for item in value) + ("\n" if value else "")
        if kind == "coverage" and isinstance(value, dict):
            return readable_coverage(value)
        if kind == "audit" and isinstance(value, dict):
            return readable_audit(value)
        if kind == "variants" and isinstance(value, dict):
            return "\n\n".join(f"# Variant: {label}\n{text}" for label, text in value.items())
        return json.dumps(value, ensure_ascii=False)
    if expected == "array":
        values = value if isinstance(value, list) else ([] if value in (None, "") else [value])
        item_spec = spec.get("items", {}) if isinstance(spec, dict) else {}
        item_type = infer_type(item_spec)
        if item_type == "string":
            converted = []
            for item in values:
                if isinstance(item, str):
                    converted.append(item)
                elif kind == "sources" and isinstance(item, dict):
                    converted.append(f"{item.get('source_id', '')}: {item.get('path') or 'path not reported'}")
                elif kind == "evidence" and isinstance(item, dict):
                    source_ids = sorted({str(e.get("source_id")) for e in item.get("evidence", []) if isinstance(e, dict) and e.get("source_id")})
                    converted.append(f"{item.get('id', '')}: {item.get('statement', '')} (sources: {', '.join(source_ids) or 'inference/none'})")
                elif kind == "groups" and isinstance(item, dict):
                    converted.append(f"{item.get('label') or item.get('id', '')}: {item.get('rationale', '')}")
                elif kind == "references" and isinstance(item, dict):
                    converted.append(formatted_reference(item))
                elif kind == "artifacts" and isinstance(item, dict):
                    converted.append(str(item.get("path")))
                elif kind in {"gaps", "contributions"} and isinstance(item, dict):
                    converted.append(str(item.get("statement", "")))
                elif kind == "changes" and isinstance(item, dict):
                    converted.append(str(item.get("reason") or item.get("after") or ""))
                elif kind == "uncertainties" and isinstance(item, dict):
                    converted.append(str(item.get("message", "")))
                else:
                    converted.append(json.dumps(item, ensure_ascii=False) if isinstance(item, (dict, list)) else str(item))
            return converted
        return values
    if expected == "boolean":
        return bool(value) if value is not None else None
    if expected in {"number", "integer"}:
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    if expected == "object":
        return value if isinstance(value, dict) else ({} if value is None else value)
    return value


def canonical_value(kind: str, context: dict) -> object:
    values = {
        "case_id": context["case_id"],
        "status": context["status"],
        "manuscript": context["manuscript"],
        "variants": context["variants"],
        "introduction": context["introduction"],
        "related_work": context["related_work"],
        "background": context["background"],
        "gap_text": context["gap_text"],
        "contribution_text": context["contribution_text"],
        "evidence": context["claims"],
        "groups": context["groups"],
        "gaps": context["gaps"],
        "contributions": context["contributions"],
        "uncertainties": context["uncertainties"],
        "changes": context["changes"],
        "artifacts": context["artifact_paths"],
        "references": context["references"],
        "bibtex": make_bibtex(context["all_references"]),
        "sources": context["sources"],
        "audit": context["audit"],
        "coverage": context["coverage"],
        "language": context["language"],
        "citation_style": context["citation_style"],
        "title": context["title"],
        "mode": context["mode"],
        "reference_count": len(context["references"]),
        "source_count": len(context["sources"]),
        "claim_count": len(context["claims"]),
        "is_complete": context["status"] == "complete",
        "workbench_version": VERSION,
    }
    return values.get(kind)


def nested_field_specs(spec: object) -> tuple[dict[str, object], set[str]]:
    if not isinstance(spec, dict):
        return {}, set()
    if isinstance(spec.get("properties"), dict):
        required = set(spec.get("required", [])) if isinstance(spec.get("required"), list) else set()
        return dict(spec["properties"]), required
    if infer_type(spec) == "object" and spec and not any(key in spec for key in ("type", "description", "items", "enum", "default")):
        return dict(spec), set(spec)
    return {}, set()


def language_variant_for_field(name: str, variants: dict) -> tuple[str | None, bool]:
    normalized = field_norm(name)
    aliases = {
        "zh": {"zh", "zhcn", "chinese", "cn"},
        "zhcn": {"zh", "zhcn", "chinese", "cn"},
        "en": {"en", "enus", "eng", "english"},
        "enus": {"en", "enus", "eng", "english"},
    }
    requested = False
    for label in variants:
        if label == "manuscript":
            continue
        label_norm = field_norm(label)
        candidates = set(aliases.get(label_norm, {label_norm}))
        for alias in candidates:
            if not alias:
                continue
            if normalized.endswith(alias) or normalized.startswith(alias) or f"{alias}manuscript" in normalized or f"manuscript{alias}" in normalized:
                return label, True
    for token in ("chinese", "zhcn", "english", "enus"):
        if token in normalized:
            requested = True
    if normalized.endswith(("zh", "cn")) or normalized.startswith(("zh", "cn")):
        requested = True
    return None, requested


def project_fields(result: dict, specs: dict[str, object], context: dict) -> None:
    for name, spec in specs.items():
        child_specs, _ = nested_field_specs(spec)
        canonical = canonical_kind(name)
        structured_manuscript = canonical == "manuscript" and infer_type(spec) == "object"
        if child_specs and not structured_manuscript:
            child = result.get(name)
            if not isinstance(child, dict):
                child = skeleton(spec, name)
            if not isinstance(child, dict):
                child = {}
            project_fields(child, child_specs, context)
            result[name] = child
            continue
        if canonical:
            value = canonical_value(canonical, context)
            # A string contract asks for readable prose, not JSON-encoded record arrays.
            if infer_type(spec) == "string" and canonical == "gaps":
                value = context["gap_text"]
            elif infer_type(spec) == "string" and canonical == "contributions":
                value = context["contribution_text"]
            if canonical == "manuscript":
                if structured_manuscript:
                    value = context["structured_manuscript"]
                variant_label, language_requested = language_variant_for_field(name, context["variants"])
                if variant_label:
                    value = context["structured_variants"][variant_label] if structured_manuscript else context["variants"][variant_label]
                elif language_requested:
                    explicit = result.get(name)
                    expected_type = dict if structured_manuscript else str
                    value = explicit if isinstance(explicit, expected_type) and explicit else ({} if structured_manuscript else "")
                    add_issue(context["audit"], "errors", "missing_variant_output", f"Language-specific field {name!r} has no matching generated variant; primary text was not substituted.")
            if canonical == "status" and isinstance(spec, dict) and isinstance(spec.get("enum"), list):
                preferred = STATUS_COMPLETE if context["status"] == "complete" else STATUS_PARTIAL
                value = choose_enum(spec["enum"], preferred)
                if not isinstance(value, str) or value.lower() not in preferred:
                    add_issue(context["audit"], "errors", "status_vocabulary_mismatch", f"Contract status enum cannot faithfully represent {context['status']!r}; an arbitrary complete value was not selected.")
            result[name] = adapt_value(value, spec, name, canonical, context)


def project_result(contract: object, context: dict) -> dict:
    kind, specs, required, allow_additional = contract_view(contract)
    if kind in {"none", "unstructured"}:
        result: dict = {}
    else:
        result = {name: skeleton(spec, name) for name, spec in specs.items()}
    if isinstance(context.get("result_overrides"), dict):
        deep_merge(result, context["result_overrides"])
    project_fields(result, specs, context)
    if allow_additional or not specs:
        defaults = {
            "case_id": "case_id",
            "status": "status",
            "manuscript": "manuscript",
            "artifacts": "artifacts",
            "sources": "sources",
            "evidence_map": "evidence",
            "references": "references",
            "related_work_groups": "groups",
            "gaps": "gaps",
            "contributions": "contributions",
            "uncertainties": "uncertainties",
            "change_records": "changes",
            "audit": "audit",
        }
        for name, canonical in defaults.items():
            if name not in result:
                result[name] = canonical_value(canonical, context)
    result["case_id"] = context["case_id"]
    return result


def missing_required_fields(contract: object, result: dict) -> list[str]:
    _, specs, required, _ = contract_view(contract)
    missing: list[str] = []

    def visit(node: object, node_specs: dict[str, object], node_required: set[str], prefix: str = "") -> None:
        for name, spec in node_specs.items():
            path = f"{prefix}.{name}" if prefix else name
            child_specs, child_required = nested_field_specs(spec)
            child_value = node.get(name) if isinstance(node, dict) else None
            if child_specs:
                visit(child_value, child_specs, child_required, path)
            if name not in node_required or name == "case_id" or canonical_kind(name):
                continue
            if child_value is None or child_value == "" or child_value == [] or child_value == {}:
                missing.append(path)

    visit(result, specs, required)
    return missing


def validate_result_contract(contract: object, result: dict, audit: dict) -> None:
    """Validate/sanitize the projected result against the supported JSON-schema subset."""
    _, root_specs, root_required, root_allow = contract_view(contract)

    def validate_value(value: object, spec: object, path: str, name: str) -> object:
        if isinstance(spec, dict) and value is None and isinstance(spec.get("type"), list) and "null" in spec["type"]:
            return None
        if isinstance(spec, dict):
            for keyword in ("$ref", "anyOf", "oneOf", "allOf", "not", "patternProperties", "contains", "dependentRequired", "if", "then", "else", "multipleOf"):
                if keyword in spec:
                    add_issue(audit, "errors", "unsupported_contract_constraint", f"{path} uses unsupported contract keyword {keyword}; validity is not assumed.", path)
        expected = infer_type(spec)
        if isinstance(spec, dict) and isinstance(spec.get("enum"), list) and value not in spec["enum"]:
            add_issue(audit, "errors", "contract_enum_violation", f"{path} is not in the declared enum.", path)
            if field_norm(name) == "status":
                preferred = STATUS_COMPLETE if value in STATUS_COMPLETE else STATUS_PARTIAL
                value = choose_enum(spec["enum"], preferred)
            elif "default" in spec:
                value = copy.deepcopy(spec["default"])
        valid = True
        if expected == "string":
            valid = isinstance(value, str)
        elif expected == "boolean":
            valid = isinstance(value, bool)
        elif expected == "number":
            valid = isinstance(value, (int, float)) and not isinstance(value, bool)
        elif expected == "integer":
            valid = isinstance(value, int) and not isinstance(value, bool)
        elif expected == "array":
            valid = isinstance(value, list)
        elif expected == "object":
            valid = isinstance(value, dict)
        if not valid:
            add_issue(audit, "errors", "contract_type_violation", f"{path} does not have declared type {expected}.", path)
            return skeleton(spec, name)
        if isinstance(spec, dict):
            if "const" in spec and value != spec["const"]:
                add_issue(audit, "errors", "contract_const_violation", f"{path} does not equal the declared const value.", path)
            if expected == "string":
                if isinstance(spec.get("minLength"), int) and len(value) < spec["minLength"]:
                    add_issue(audit, "errors", "contract_minlength_violation", f"{path} is shorter than minLength={spec['minLength']}.", path)
                if isinstance(spec.get("maxLength"), int) and len(value) > spec["maxLength"]:
                    add_issue(audit, "errors", "contract_maxlength_violation", f"{path} exceeds maxLength={spec['maxLength']}.", path)
                if isinstance(spec.get("pattern"), str):
                    try:
                        if re.search(spec["pattern"], value) is None:
                            add_issue(audit, "errors", "contract_pattern_violation", f"{path} does not match the declared pattern.", path)
                    except re.error as exc:
                        add_issue(audit, "errors", "invalid_contract_pattern", f"{path} has invalid contract regex: {exc}.", path)
            if expected == "array":
                if isinstance(spec.get("minItems"), int) and len(value) < spec["minItems"]:
                    add_issue(audit, "errors", "contract_minitems_violation", f"{path} has fewer than minItems={spec['minItems']}.", path)
                if isinstance(spec.get("maxItems"), int) and len(value) > spec["maxItems"]:
                    add_issue(audit, "errors", "contract_maxitems_violation", f"{path} exceeds maxItems={spec['maxItems']}.", path)
                if spec.get("uniqueItems") is True:
                    serialized = [json.dumps(item, ensure_ascii=False, sort_keys=True) for item in value]
                    if len(set(serialized)) != len(serialized):
                        add_issue(audit, "errors", "contract_uniqueitems_violation", f"{path} contains duplicate items.", path)
            if expected == "object":
                if isinstance(spec.get("minProperties"), int) and len(value) < spec["minProperties"]:
                    add_issue(audit, "errors", "contract_minproperties_violation", f"{path} has too few properties.", path)
                if isinstance(spec.get("maxProperties"), int) and len(value) > spec["maxProperties"]:
                    add_issue(audit, "errors", "contract_maxproperties_violation", f"{path} has too many properties.", path)
            if expected in {"number", "integer"}:
                for keyword, comparison in (("minimum", lambda a, b: a < b), ("maximum", lambda a, b: a > b), ("exclusiveMinimum", lambda a, b: a <= b), ("exclusiveMaximum", lambda a, b: a >= b)):
                    if isinstance(spec.get(keyword), (int, float)) and comparison(value, spec[keyword]):
                        add_issue(audit, "errors", "contract_numeric_bound_violation", f"{path} violates {keyword}={spec[keyword]}.", path)
        if expected == "array" and isinstance(spec, dict) and "items" in spec:
            item_spec = spec["items"]
            for index, item in enumerate(value):
                value[index] = validate_value(item, item_spec, f"{path}[{index}]", name)
        if expected == "object":
            child_specs, child_required = nested_field_specs(spec)
            if child_specs and isinstance(value, dict):
                child_allow = spec.get("additionalProperties") is not False if isinstance(spec, dict) else True
                visit(value, child_specs, child_required, child_allow, path)
        return value

    def visit(node: dict, specs: dict[str, object], required: set[str], allow: bool, prefix: str = "", root: bool = False) -> None:
        if not allow:
            for key in list(node):
                if key not in specs and not (root and key == "case_id"):
                    add_issue(audit, "errors", "contract_additional_field", f"Undeclared field {prefix + '.' if prefix else ''}{key} was removed under additionalProperties:false.")
                    del node[key]
        for name, spec in specs.items():
            path = f"{prefix}.{name}" if prefix else name
            if name not in node:
                if name in required:
                    add_issue(audit, "errors", "contract_missing_field", f"Required field {path} is absent.", path)
                continue
            node[name] = validate_value(node[name], spec, path, name)

    visit(result, root_specs, root_required, root_allow, root=True)


def output_artifacts(output: Path) -> list[dict]:
    artifacts = []
    if not output.exists():
        return artifacts
    for path in sorted(output.rglob("*")):
        if not path.is_file() or path.is_symlink() or path.name == "result.json":
            continue
        rel = path.relative_to(output).as_posix()
        artifacts.append({"path": rel, "bytes": path.stat().st_size})
    return artifacts


def save_build_outputs(output: Path, context: dict) -> None:
    output.mkdir(parents=True, exist_ok=True)
    atomic_text(output / "manuscript.md", context["manuscript"])
    structured_output = {
        "case_id": context["case_id"],
        "language": context["language"],
        "citation_style": context["citation_style"],
        **copy.deepcopy(context["structured_manuscript"]),
        "variants": {label: copy.deepcopy(document) for label, document in context["structured_variants"].items() if label != "manuscript"},
    }
    write_json(output / "manuscript.json", structured_output)
    for label, text in context["variants"].items():
        if label != "manuscript":
            atomic_text(output / f"manuscript_{label}.md", text)
    evidence = {
        "case_id": context["case_id"],
        "claims": context["claims"],
        "related_work_groups": context["groups"],
        "gaps": context["gaps"],
        "contributions": context["contributions"],
        "coverage": context["coverage"],
        "semantic_review_note": "Exact quote/locator validation does not establish that a clause faithfully represents its source; semantic review remains necessary.",
    }
    write_json(output / "evidence_map.json", evidence)
    atomic_text(output / "evidence_map.md", evidence_map_markdown(context["claims"], context["gaps"], context["contributions"]))
    write_json(output / "sources.json", {"case_id": context["case_id"], "sources": context["sources"], "coverage": context["coverage"]})
    atomic_text(output / "references.bib", make_bibtex(context["all_references"]))
    lines = []
    for ref in context["references"]:
        prefix = f"[{ref['citation_number']}] " if ref.get("citation_number") else "- "
        lines.append(prefix + formatted_reference(ref))
    atomic_text(output / "references.md", "\n".join(lines) + ("\n" if lines else ""))
    write_json(output / "changes.json", context["changes"])
    write_json(output / "uncertainties.json", context["uncertainties"])


def initial_result(case: dict, output: Path, contract: object) -> None:
    case_id = case.get("case_id") if isinstance(case, dict) else None
    if case_id is None and isinstance(case, dict):
        case_id = case.get("id")
    context = {
        "case_id": case_id,
        "status": "partial",
        "mode": "generate",
        "language": "",
        "citation_style": "numeric",
        "title": "",
        "manuscript": "",
        "variants": {"manuscript": ""},
        "structured_manuscript": {"title": "", "sections": []},
        "structured_variants": {"manuscript": {"title": "", "sections": []}},
        "introduction": "",
        "related_work": "",
        "background": "",
        "gap_text": "",
        "contribution_text": "",
        "claims": [],
        "references": [],
        "all_references": [],
        "groups": [],
        "gaps": [],
        "contributions": [],
        "sources": [],
        "coverage": {},
        "changes": [{"type": "initialized", "reason": "Created an honest partial result before source extraction and composition."}],
        "uncertainties": [{"kind": "not_started", "message": "Source review and composition have not completed."}],
        "audit": {"errors": [], "warnings": [], "checks": {"initialized_before_extraction": True}},
        "result_overrides": {},
        "artifact_paths": [],
    }
    write_json(output / "result.json", project_result(contract, context))


def command_init(args: argparse.Namespace) -> int:
    input_dir = Path(args.input).resolve()
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    case_path = input_dir / "case.json"
    if not case_path.is_file():
        print(json.dumps({"ok": False, "error": f"Missing {case_path}"}), flush=True)
        return 2
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    case = load_json(case_path)
    if not isinstance(case, dict):
        raise ValueError("case.json must contain an object")
    case_id = case.get("case_id", case.get("id"))
    run_path = work / "run.json"
    if run_path.exists():
        old = load_json(run_path)
        if old.get("case_id") != case_id or Path(old.get("input_dir", "")).resolve() != input_dir:
            raise ValueError("This work directory belongs to a different case/input; choose fresh directories.")
        if (work / "source_index.json").is_file() and (work / "draft.json").is_file() and (output / "result.json").is_file():
            print(json.dumps({"ok": True, "resumed": True, "case_id": case_id, "draft": str(work / 'draft.json'), "result": str(output / 'result.json'), "next": "Continue editing draft.json, then run build."}, ensure_ascii=False, indent=2))
            return 0
    contract = case.get("output_contract")
    # The required first durable artifact precedes all extraction work.
    if not (output / "result.json").exists():
        initial_result(case, output, contract)
    run = {
        "schema_version": "1.0",
        "workbench_version": VERSION,
        "input_dir": str(input_dir),
        "work_dir": str(work),
        "output_dir": str(output),
        "case_id": case_id,
        "case_id_source": "case_id" if "case_id" in case else ("id" if "id" in case else None),
        "output_contract": contract,
        "created_at": utc_now(),
    }
    write_json(run_path, run)
    if not (work / "draft.json").exists():
        write_json(work / "draft.json", draft_template())
    index = inventory(input_dir, work, timeout=args.timeout, budget=args.extraction_budget)
    write_json(work / "source_index.json", index)
    write_json(output / "sources.json", {"case_id": case_id, "sources": [public_source(s, {}) for s in index["sources"]]})
    # Re-project the early partial result with the actual independent inventory.
    context, audit = build_context(draft_template(), index, work, output, case_id)
    context["changes"] = [{"type": "initialized", "reason": "Inventoried and extracted supplied sources; composition remains incomplete."}]
    context["uncertainties"] = [{"kind": "not_started", "message": "The manuscript draft is not complete; use work/draft.json and rebuild."}]
    context["artifact_paths"] = output_artifacts(output)
    write_json(output / "result.json", project_result(contract, context))
    statuses = {}
    for source in index["sources"]:
        statuses[source["extraction_status"]] = statuses.get(source["extraction_status"], 0) + 1
    _, specs, required, _ = contract_view(contract)
    print(json.dumps({
        "ok": True,
        "case_id": case_id,
        "sources": len(index["sources"]),
        "extraction_statuses": statuses,
        "contract_fields": list(specs),
        "required_fields": sorted(required),
        "draft": str(work / "draft.json"),
        "result": str(output / "result.json"),
        "next": "Read actual sources, complete draft.json, then run build.",
    }, ensure_ascii=False, indent=2))
    return 0


def load_run(work: Path) -> dict:
    run = load_json(work / "run.json")
    if not isinstance(run, dict):
        raise ValueError("run.json is invalid")
    return run


def command_show(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    index = load_json(work / "source_index.json")
    source = next((s for s in index["sources"] if s["id"] == args.source), None)
    if not source:
        print(json.dumps({"ok": False, "error": f"Unknown source {args.source}"}))
        return 2
    if args.page is not None:
        text = page_text(source, work, args.page)
        start = 1
    else:
        text = source_text(source, work)
        start = args.start_line
    lines = text.splitlines()
    selected = lines[start - 1:start - 1 + args.max_lines]
    payload = {
        "source": {k: v for k, v in source.items() if k not in {"page_files"}},
        "page": args.page,
        "start_line": start,
        "returned_lines": len(selected),
        "total_lines": len(lines),
        "text": "\n".join(f"{n}: {line}" for n, line in enumerate(selected, start)),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def command_search(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    index = load_json(work / "source_index.json")
    query = norm(args.query).casefold()
    matches = []
    for source in index["sources"]:
        if args.source and source["id"] != args.source:
            continue
        if source.get("page_files"):
            units = [(item["page"], page_text(source, work, item["page"])) for item in source["page_files"]]
        else:
            units = [(None, source_text(source, work))]
        for page, text in units:
            for number, line in enumerate(text.splitlines(), 1):
                if query in norm(line).casefold():
                    matches.append({"source_id": source["id"], "path": source["relative_path"], "page": page, "line": number, "text": line[:700]})
                    if len(matches) >= args.limit:
                        print(json.dumps({"ok": True, "query": args.query, "matches": matches}, ensure_ascii=False, indent=2))
                        return 0
    print(json.dumps({"ok": True, "query": args.query, "matches": matches}, ensure_ascii=False, indent=2))
    return 0


def command_register_text(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    index_path = work / "source_index.json"
    index = load_json(index_path)
    source = next((s for s in index["sources"] if s["id"] == args.source), None)
    if not source:
        raise ValueError(f"Unknown source {args.source}")
    text_file = work_path(work, args.text_file)
    text = read_utf8(text_file)
    if not norm(text):
        raise ValueError("Refusing to register an empty text extraction")
    previous = {"status": source.get("extraction_status"), "text_path": source.get("text_path"), "text_sha256": source.get("text_sha256")}
    source.setdefault("extraction_history", []).append(previous)
    pages = None
    page_numbers = None
    marker = re.compile(r"^=== PDF_PAGE:?\s*(\d+)\s*===\s*$", re.M)
    matches = list(marker.finditer(text))
    if matches:
        pages = []
        page_numbers = [int(match.group(1)) for match in matches]
        if any(number < 1 for number in page_numbers) or len(set(page_numbers)) != len(page_numbers):
            raise ValueError("OCR PDF_PAGE markers must be positive and unique")
        for i, match in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            pages.append(text[match.end():end])
    save_extracted_text(source, text, work, pages, page_numbers)
    source["extraction_status"] = args.status
    source["error"] = None
    write_json(index_path, index)
    print(json.dumps({"ok": True, "source_id": args.source, "status": args.status, "text_sha256": source["text_sha256"], "pages": len(pages) if pages else source.get("page_count")}))
    return 0


def publish_staged_text(stage: Path, output: Path, work: Path) -> None:
    new_files = {path.relative_to(stage).as_posix() for path in stage.rglob("*") if path.is_file()}
    for relative in sorted(new_files):
        source = stage / relative
        target = output / relative
        target.resolve().parent.relative_to(output.resolve())
        atomic_text(target, read_utf8(source))
    owned_path = work / "published_files.json"
    old_files = set(load_json(owned_path)) if owned_path.exists() else set()
    for relative in sorted(old_files - new_files):
        # Only obsolete variant manuscripts are disposable; never remove unrelated user artifacts.
        if re.fullmatch(r"manuscript_[A-Za-z0-9_-]+\.md", relative):
            target = (output / relative).resolve()
            target.relative_to(output.resolve())
            if target.is_file() and not target.is_symlink():
                target.unlink()
    write_json(owned_path, sorted(new_files))


def force_noncomplete_result(output: Path, contract: object, case_id: object, message: str) -> None:
    output.mkdir(parents=True, exist_ok=True)
    result_path = output / "result.json"
    try:
        result = load_json(result_path) if result_path.exists() else {"case_id": case_id}
        if not isinstance(result, dict):
            result = {"case_id": case_id}
    except Exception:
        result = {"case_id": case_id}
    _, specs, _, allow = contract_view(contract)
    failure_audit = {"errors": [{"code": "build_exception", "message": message, "location": "build"}], "warnings": [], "checks": {"semantic_correctness_proven": False}, "semantic_review_required": True}

    def visit(node: dict, node_specs: dict[str, object]) -> None:
        for name in list(node):
            kind = canonical_kind(name)
            spec = node_specs.get(name)
            value = node.get(name)
            if kind == "status":
                if isinstance(spec, dict) and isinstance(spec.get("enum"), list):
                    node[name] = choose_enum(spec["enum"], STATUS_PARTIAL)
                else:
                    node[name] = "partial"
            elif kind == "is_complete":
                node[name] = False
            elif kind == "audit":
                node[name] = failure_audit
            elif kind == "uncertainties" and isinstance(value, list):
                value.append({"kind": "build_error", "message": message})
            child_specs, _ = nested_field_specs(spec)
            if child_specs and isinstance(value, dict):
                visit(value, child_specs)
    visit(result, specs)
    if "status" not in result and (allow or not specs):
        result["status"] = "partial"
    result["case_id"] = case_id
    if "uncertainties" not in result and (allow or not specs):
        result["uncertainties"] = [{"kind": "build_error", "message": message}]
    validate_result_contract(contract, result, failure_audit)
    write_json(output / "audit.json", failure_audit)
    write_json(result_path, result)


def command_build(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    run = load_run(work)
    output = Path(args.output).resolve() if args.output else Path(run["output_dir"]).resolve()
    try:
        draft = load_json(work / "draft.json")
    except (OSError, json.JSONDecodeError) as exc:
        message = f"Cannot read draft.json: {exc}"
        force_noncomplete_result(output, run.get("output_contract"), run.get("case_id"), message)
        print(json.dumps({"ok": False, "status": "partial", "error": message, "result": str(output / 'result.json'), "note": "Prior valid manuscript artifacts were preserved but the result is no longer complete."}, ensure_ascii=False))
        return 2
    try:
        index = load_json(work / "source_index.json")
        context, audit = build_context(draft, index, work, output, run.get("case_id"))
        if not isinstance(run.get("case_id"), str) or not run.get("case_id", "").strip():
            add_issue(audit, "errors", "missing_case_id", "The input case did not supply a non-empty string case_id/id; no identifier was invented.")
            context["status"] = "partial"
        with tempfile.TemporaryDirectory(prefix=".build-stage-", dir=str(work)) as stage_name:
            stage = Path(stage_name)
            save_build_outputs(stage, context)
            for name in ("manuscript.json", "evidence_map.json", "sources.json", "changes.json", "uncertainties.json"):
                load_json(stage / name)
            publish_staged_text(stage, output, work)
    except Exception as exc:
        message = f"Build failed before publication: {type(exc).__name__}: {exc}"
        force_noncomplete_result(output, run.get("output_contract"), run.get("case_id"), message)
        print(json.dumps({"ok": False, "status": "partial", "error": message, "result": str(output / 'result.json')}, ensure_ascii=False))
        return 2

    def checked_projection() -> dict:
        projected = project_result(run.get("output_contract"), context)
        validate_result_contract(run.get("output_contract"), projected, audit)
        return projected

    context["artifact_paths"] = output_artifacts(output)
    result = checked_projection()
    missing = missing_required_fields(run.get("output_contract"), result)
    for name in missing:
        add_issue(audit, "errors", "unmapped_required_contract_field", f"Required output_contract field {name!r} is empty; supply a truthful result_overrides value or revise the projection.")
    if missing:
        context["uncertainties"].extend({"kind": "contract", "message": f"Required field {name} remains unfilled."} for name in missing)
    if audit["errors"]:
        context["status"] = "partial"
    result = checked_projection()
    write_json(output / "audit.json", audit)
    context["artifact_paths"] = output_artifacts(output)
    result = checked_projection()
    if audit["errors"]:
        context["status"] = "partial"
        result = checked_projection()
    write_json(output / "audit.json", audit)
    write_json(output / "result.json", result)
    # Reopen all required JSON artifacts and verify that every declared artifact exists.
    disk_errors = []
    for name in ("result.json", "manuscript.json", "evidence_map.json", "sources.json", "changes.json", "uncertainties.json", "audit.json"):
        try:
            load_json(output / name)
        except Exception as exc:
            disk_errors.append(f"{name}: {exc}")
    for item in context["artifact_paths"]:
        if not (output / item["path"]).is_file():
            disk_errors.append(f"Missing artifact {item['path']}")
    print(json.dumps({
        "ok": not disk_errors,
        "status": context["status"],
        "contract_status": result.get("status"),
        "errors": len(audit["errors"]),
        "warnings": len(audit["warnings"]),
        "disk_errors": disk_errors,
        "manuscript": str(output / "manuscript.md"),
        "result": str(output / "result.json"),
        "audit": str(output / "audit.json"),
        "note": "Mechanical checks do not prove semantic fidelity; inspect source-to-clause meaning before completion.",
    }, ensure_ascii=False, indent=2))
    return 1 if disk_errors else 0


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="Write early partial result, inventory and extract actual inputs")
    init.add_argument("--input", default="/input")
    init.add_argument("--work", default="/app/work")
    init.add_argument("--output", default="/app/output")
    init.add_argument("--timeout", type=int, default=45, help="Per-PDF text extraction timeout in seconds")
    init.add_argument("--extraction-budget", type=int, default=180, help="Aggregate extraction budget; reserve time for reading and writing")
    init.set_defaults(func=command_init)
    show = sub.add_parser("show", help="Show one extracted source with bounded line output")
    show.add_argument("--work", default="/app/work")
    show.add_argument("--source", required=True)
    show.add_argument("--page", type=int)
    show.add_argument("--start-line", type=int, default=1)
    show.add_argument("--max-lines", type=int, default=220)
    show.set_defaults(func=command_show)
    search = sub.add_parser("search", help="Literal case-insensitive search with bounded matches")
    search.add_argument("--work", default="/app/work")
    search.add_argument("--query", required=True)
    search.add_argument("--source")
    search.add_argument("--limit", type=int, default=12)
    search.set_defaults(func=command_search)
    register = sub.add_parser("register-text", help="Register actual OCR/repaired extraction stored inside work")
    register.add_argument("--work", default="/app/work")
    register.add_argument("--source", required=True)
    register.add_argument("--text-file", required=True)
    register.add_argument("--status", choices=["full_text", "abstract_only", "ocr"], required=True)
    register.set_defaults(func=command_register_text)
    build = sub.add_parser("build", help="Validate draft, render editable artifacts, and project result.json")
    build.add_argument("--work", default="/app/work")
    build.add_argument("--output")
    build.set_defaults(func=command_build)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = make_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
