#!/usr/bin/env python3
"""Deterministic scaffolding and audits for meaning-preserving academic polishing.

Python 3.9+; standard library only. This program does not polish language.
The agent supplies reviewed sentence decisions; the program preserves coverage,
assembles editable text, checks protected content, and fills result.json.
"""

from __future__ import annotations

import argparse
import copy
import difflib
import hashlib
import json
import math
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

VERSION = "1.2.1"
SCHEMA_KEYS = {
    "type", "properties", "items", "required", "default",
    "enum", "const", "additionalProperties", "$schema", "$ref",
}
CANDIDATE_KEY = re.compile(
    r"(?:text|manuscript|source|content|abstract|draft|section|paragraph|original)",
    re.I,
)
EXCLUDED_KEY = re.compile(
    r"(?:output_contract|instruction|prompt|rubric|expected|whiteboard|task)", re.I
)
CHANGE_TYPES = {
    "grammar", "syntax", "spelling", "punctuation", "word_choice",
    "collocation", "terminology", "academic_tone", "clarity", "concision",
    "cohesion", "formatting", "translation", "other",
}
NO_VALUE = object()


class PolishError(Exception):
    pass


def read_text(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise PolishError(
            f"{path} is not valid UTF-8 ({exc}). Convert a copy to UTF-8; "
            "do not silently replace unreadable characters."
        ) from exc
    if "\ufffd" in text:
        raise PolishError(f"{path} contains U+FFFD replacement characters; encoding needs review.")
    return text


def read_json(path: Path) -> Any:
    try:
        return json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise PolishError(f"Invalid JSON in {path}: {exc}") from exc


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_json(path: Path, value: Any) -> None:
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_schema(value: Any) -> bool:
    return isinstance(value, dict) and bool(SCHEMA_KEYS.intersection(value))


def contract_properties(contract: Any) -> Dict[str, Any]:
    if isinstance(contract, list):
        properties: Dict[str, Any] = {}
        for item in contract:
            if isinstance(item, str):
                properties[item] = {"type": "string"}
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                if isinstance(name, str) and name:
                    properties[name] = item
        return properties
    if not isinstance(contract, dict):
        return {}
    if isinstance(contract.get("properties"), dict):
        return contract["properties"]
    if isinstance(contract.get("fields"), dict):
        return contract["fields"]
    if isinstance(contract.get("fields"), list):
        return contract_properties(contract["fields"])
    if is_schema(contract) and contract.get("type") != "object":
        return {}
    return {
        key: value for key, value in contract.items()
        if key not in {"$schema", "$id", "title", "description", "additionalProperties"}
    }


def placeholder(schema: Any) -> Any:
    if isinstance(schema, list):
        return []
    if not isinstance(schema, dict):
        if schema in ("string", "text"):
            return ""
        if schema in ("array", "list"):
            return []
        if schema in ("object", "map"):
            return {}
        return None
    if "default" in schema:
        return copy.deepcopy(schema["default"])
    if "const" in schema:
        return copy.deepcopy(schema["const"])
    properties = schema.get("properties")
    if isinstance(properties, dict):
        return {key: placeholder(value) for key, value in properties.items()}
    if isinstance(schema.get("fields"), (dict, list)):
        return {key: placeholder(value) for key, value in contract_properties(schema["fields"]).items()}
    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        schema_type = next((item for item in schema_type if item != "null"), "null")
    if schema_type in ("object", "map"):
        return {}
    if schema_type in ("array", "list"):
        return []
    if schema_type in ("string", "text"):
        return ""
    if schema_type in ("number", "integer", "boolean", "null"):
        return None
    if schema_type is not None or is_schema(schema):
        return None
    # A plain output_contract often maps field names directly to nested fields.
    return {key: placeholder(value) for key, value in schema.items()}


def case_identifier(case: Any) -> str:
    if not isinstance(case, dict):
        return ""
    value = case.get("case_id", case.get("id", ""))
    return "" if value is None else str(value)


def iter_json_strings(value: Any, pointer: str = "") -> Iterable[Tuple[str, str, str]]:
    if isinstance(value, dict):
        for key, child in value.items():
            child_pointer = f"{pointer}/{str(key).replace('~', '~0').replace('/', '~1')}"
            yield from iter_json_strings(child, child_pointer)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from iter_json_strings(child, f"{pointer}/{index}")
    elif isinstance(value, str):
        key = pointer.rsplit("/", 1)[-1]
        yield pointer, key, value


def discover_candidates(case: Any, candidate_dir: Path) -> List[Dict[str, Any]]:
    candidates = []
    for pointer, key, text in iter_json_strings(case):
        if len(text.strip()) < 40 or EXCLUDED_KEY.search(pointer) or not CANDIDATE_KEY.search(key):
            continue
        candidate_id = f"C{len(candidates) + 1:03d}"
        path = candidate_dir / f"{candidate_id}.txt"
        write_text(path, text)
        candidates.append({
            "candidate_id": candidate_id,
            "json_pointer": pointer,
            "path": str(path),
            "characters": len(text),
            "sha256": sha256_text(text),
        })
    return candidates


def input_inventory(input_dir: Path) -> List[Dict[str, Any]]:
    records = []
    if not input_dir.is_dir():
        return records
    for path in sorted(p for p in input_dir.rglob("*") if p.is_file()):
        records.append({
            "path": str(path),
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        })
    return records


def required_paths(schema: Any, prefix: str = "") -> List[str]:
    paths: List[str] = []
    if not isinstance(schema, dict):
        return paths
    properties = schema.get("properties")
    if not isinstance(properties, dict) and isinstance(schema.get("fields"), (dict, list)):
        properties = contract_properties(schema["fields"])
        required = schema.get("required", list(properties))
    else:
        required = schema.get("required", [])
    if isinstance(properties, dict):
        # JSON Schema required-ness is conditional on every ancestor being present.
        # Optional subtrees are validated by validate_schema_subset when supplied;
        # their children must not become mandatory in an otherwise valid omission.
        for key in required if isinstance(required, list) else []:
            if isinstance(key, str) and key in properties:
                path = f"{prefix}.{key}" if prefix else key
                paths.append(path)
                paths.extend(required_paths(properties[key], path))
    return paths


def value_at_path(value: Any, path: str) -> Any:
    current = value
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return NO_VALUE
        current = current[part]
    return current


def command_init(args: argparse.Namespace) -> Dict[str, Any]:
    case_path = Path(args.case).resolve()
    task_path = Path(args.task).resolve()
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    case = read_json(case_path)
    if not isinstance(case, dict):
        raise PolishError("case.json must contain a JSON object.")
    if not task_path.is_file():
        raise PolishError(f"Task file not found: {task_path}")
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    case_id = case_identifier(case)
    contract = case.get("output_contract", {})
    properties = contract_properties(contract)
    template = {key: placeholder(value) for key, value in properties.items()}
    template["case_id"] = case_id
    if "status" in template or not strict_root(contract):
        template["status"] = "partial"
    if "uncertainties" not in template and not isinstance(contract, dict):
        template["uncertainties"] = []
    if not case_id:
        template["uncertainties"] = [{
            "kind": "missing_material", "issue": "case_id is absent from case.json",
            "needs_human": True, "blocking": True,
        }]
    write_json(work / "output_contract.json", contract)
    write_json(work / "result-template.json", template)
    candidates = discover_candidates(case, work / "candidates")
    files = input_inventory(Path(args.input_dir).resolve() if args.input_dir else case_path.parent)
    brief = {
        "skill_version": VERSION,
        "case_id": case_id,
        "task_path": str(task_path),
        "case_path": str(case_path),
        "contract_path": str(work / "output_contract.json"),
        "template_path": str(work / "result-template.json"),
        "required_paths": required_paths(contract),
        "candidates": candidates,
        "input_files": files,
        "note": "Candidates are conveniences, not a scope decision. Read task.md and actual materials.",
    }
    write_json(work / "brief.json", brief)
    write_json(output / "result.json", template)
    return {
        "ok": True, "case_id": case_id, "contract_fields": list(properties),
        "candidates": len(candidates), "input_files": len(files),
        "partial_result": str(output / "result.json"), "brief": str(work / "brief.json"),
    }


def parse_source_argument(value: str, index: int) -> Tuple[str, Path]:
    if "=" in value:
        source_id, raw_path = value.split("=", 1)
    else:
        source_id, raw_path = f"source{index}", value
    if not re.fullmatch(r"[A-Za-z0-9_-]+", source_id):
        raise PolishError(f"Invalid source ID {source_id!r}; use letters, digits, '_' or '-'.")
    path = Path(raw_path).resolve()
    if not path.is_file():
        raise PolishError(f"Source file not found: {path}")
    return source_id, path


LATEX_MATH_ENVIRONMENTS = r"(?:equation|align|gather|multline|eqnarray|flalign|alignat|aligned|alignedat|gathered|math|displaymath|split|cases|matrix|pmatrix|bmatrix|vmatrix|smallmatrix|subarray|array)"
LATEX_CITATION_COMMAND_PATTERN = (
    r"\\[A-Za-z]*cite[A-Za-z]*\*?"
    r"\s*(?:\[[^\]]*\]\s*){0,2}\{[^{}]*\}"
)
LATEX_CROSSREF_COMMAND_PATTERN = (
    r"\\(?:ref|eqref|autoref|cref|Cref|label)\*?"
    r"\s*(?:\[[^\]]*\]\s*){0,2}\{[^{}]*\}"
)
LATEX_REFERENCE_COMMAND_PATTERN = (
    rf"(?:{LATEX_CITATION_COMMAND_PATTERN}|{LATEX_CROSSREF_COMMAND_PATTERN})"
)
LATEX_ENVIRONMENT_PATTERN = rf"\\begin\{{({LATEX_MATH_ENVIRONMENTS}\*?)\}}.*?\\end\{{\1\}}"
LATEX_ENVIRONMENT_TAG_PATTERN = r"\\(?:begin|end)\{[^{}]+\}"
LATEX_BLOCK_ENVIRONMENT_PATTERN = rf"\\begin\{{(?:{LATEX_MATH_ENVIRONMENTS}\*?|table\*?|tabular\*?|tabularx|figure\*?|tikzpicture|lstlisting|verbatim\*?|algorithm\*?|itemize|enumerate|description)\}}"


def math_spans(text: str) -> List[Tuple[int, int]]:
    patterns = [
        LATEX_ENVIRONMENT_PATTERN,
        r"\$\$.*?\$\$", r"(?<!\\)\$(?!\$).*?(?<!\\)\$",
        r"\\\(.*?\\\)", r"\\\[.*?\\\]", r"`[^`\n]*`",
    ]
    spans = []
    for pattern in patterns:
        spans.extend(match.span() for match in re.finditer(pattern, text, re.S))
    return spans


def inside_spans(position: int, spans: List[Tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in spans)


def sentence_parts(block: str) -> List[Tuple[str, str]]:
    # Keep tables, headings, lists, display environments, and code as block units.
    stripped = block.lstrip()
    if (
        not stripped or stripped.startswith(("#", "|", "```", "<"))
        or re.match(LATEX_BLOCK_ENVIRONMENT_PATTERN, stripped)
        or re.match(r"(?:[-+*]|\d+[.)])\s", stripped)
        or "\n|" in block
    ):
        return [(block, "")]
    spans = math_spans(block)
    boundaries = []
    abbreviation = re.compile(
        r"(?:Fig|Figs|Eq|Eqs|Sec|Sections?|Ref|Refs|Dr|Prof|Mr|Ms|vs|etc|e\.g|i\.e|et al)\.$",
        re.I,
    )
    # Only citation commands trail the preceding sentence. A command such as
    # \ref{sec:a} or \cref*{sec:b} can instead be the subject of the next one.
    citation_core = rf"(?:\[(?:\d+[\s,;:\-–—]*)+\]|{LATEX_CITATION_COMMAND_PATTERN})"
    citation_ahead = re.compile(citation_core)
    trailing_citation = re.compile(rf"[ \t]*{citation_core}")
    index = 0
    while index < len(block):
        char = block[index]
        if char not in ".!?。！？" or inside_spans(index, spans):
            index += 1
            continue
        if char == ".":
            previous = block[index - 1] if index else ""
            following = block[index + 1] if index + 1 < len(block) else ""
            if previous.isdigit() and following.isdigit():
                index += 1
                continue
            prefix = block[max(0, index - 12):index + 1]
            if abbreviation.search(prefix):
                index += 1
                continue
            if following and not following.isspace() and not (following in "\"'”’)]}" or "\u4e00" <= following <= "\u9fff"):
                if not citation_ahead.match(block, index + 1):
                    index += 1
                    continue
        end = index + 1
        while end < len(block) and block[end] in ".!?。！？\"'”’)]}":
            end += 1
        citation_match = trailing_citation.match(block, end)
        if citation_match:
            end = citation_match.end()
            while end < len(block) and block[end] in ".!?。！？\"'”’)]}":
                end += 1
        after_end = end
        while after_end < len(block) and block[after_end].isspace():
            after_end += 1
        # A period within a token is not a boundary; terminal punctuation is.
        boundaries.append((end, after_end))
        index = after_end
    if not boundaries:
        return [(block, "")]
    parts = []
    start = 0
    for end, after_end in boundaries:
        if end > start:
            parts.append((block[start:end], block[end:after_end]))
        start = after_end
    if start < len(block):
        parts.append((block[start:], ""))
    return parts


def segment_source(source_id: str, path: Path, text: str) -> List[Dict[str, Any]]:
    units: List[Dict[str, Any]] = []
    separator = re.compile(r"\n[ \t]*\n+")

    def append_block(block: str, before: str, start: int, end: int, number: int) -> None:
        if not block:
            return
        block_id = f"P{number:04d}"
        for sentence_number, (original, after) in enumerate(sentence_parts(block), 1):
            if not original:
                continue
            units.append({
                "unit_id": f"{source_id}:{block_id}.S{sentence_number:02d}",
                "source_id": source_id,
                "source_path": str(path),
                "block_id": block_id,
                "sentence": sentence_number,
                "original": original,
                "after": after,
                "before": before if sentence_number == 1 else "",
                "block_start": start,
                "block_end": end,
                "sha256": sha256_text(original),
            })

    position = 0
    pending_separator = ""
    block_number = 0
    for match in separator.finditer(text):
        block = text[position:match.start()]
        if block:
            block_number += 1
            append_block(block, pending_separator, position, match.start(), block_number)
            pending_separator = ""
        pending_separator += match.group(0)
        position = match.end()
    final_block = text[position:]
    if final_block:
        block_number += 1
        append_block(final_block, pending_separator, position, len(text), block_number)
    elif pending_separator and units:
        # Preserve trailing blank lines without inventing an empty content unit.
        units[-1]["after"] += pending_separator
    reconstructed = "".join(unit["before"] + unit["original"] + unit["after"] for unit in units)
    if reconstructed != text:
        raise PolishError(f"Internal segmentation coverage failure for {path}; no changes were made.")
    return units


def build_scope_manifest(work: Path, sources: List[Dict[str, Any]], brief: Dict[str, Any]) -> Dict[str, Any]:
    """Create an explicit denominator of candidate targets and supplied materials."""
    selected_by_path = {str(Path(source["path"]).resolve()): source["source_id"] for source in sources}
    selected_by_hash = {source["sha256"]: source["source_id"] for source in sources}
    entries = [{
        "ref": f"target:{source['source_id']}", "path": source["path"], "sha256": source["sha256"],
        "disposition": "included", "source_id": source["source_id"],
        "reason": "Explicitly selected segmentation target.",
    } for source in sources]
    control_paths = {
        str(Path(brief[key]).resolve()) for key in ("case_path", "task_path") if brief.get(key)
    }
    for candidate in brief.get("candidates", []):
        source_id = selected_by_hash.get(candidate.get("sha256"))
        entries.append({
            "ref": f"candidate:{candidate['candidate_id']}", "path": candidate["path"],
            "json_pointer": candidate.get("json_pointer", ""), "sha256": candidate.get("sha256", ""),
            "disposition": "included" if source_id else "pending",
            "source_id": source_id or "",
            "reason": "Content hash matches a selected target." if source_id else "",
        })
    for record in brief.get("input_files", []):
        path = str(Path(record["path"]).resolve())
        source_id = selected_by_path.get(path)
        if source_id:
            disposition, reason = "included", "Exact path is a selected target."
        elif path in control_paths:
            disposition, reason = "excluded", "Control metadata/task file, not a polishing target."
        else:
            disposition, reason = "pending", ""
        entries.append({
            "ref": f"file:{path}", "path": path, "sha256": record.get("sha256", ""), "disposition": disposition,
            "source_id": source_id or "", "reason": reason,
        })
    task_path = Path(brief["task_path"]) if brief.get("task_path") else None
    return {
        "case_id": str(brief.get("case_id", "")),
        "task_sha256": sha256_file(task_path) if task_path and task_path.is_file() else "",
        "entries": entries,
        "instructions": "Review every pending entry against task.md. Set included with a segmented source_id, or excluded with a concrete reason. Do not exclude an unread target merely to obtain a clean audit.",
    }


def preserve_scope_decisions(scope: Dict[str, Any], previous: Any) -> int:
    """Carry forward only same-case, same-task, unchanged-content decisions."""
    if not isinstance(previous, dict) or not isinstance(previous.get("entries"), list):
        return 0
    if any(previous.get(key, "") != scope.get(key, "") for key in ("case_id", "task_sha256")):
        return 0
    previous_by_ref = {
        entry.get("ref"): entry for entry in previous["entries"]
        if isinstance(entry, dict) and isinstance(entry.get("ref"), str)
    }
    preserved = 0
    for entry in scope["entries"]:
        # Explicitly selected targets always remain included.
        if entry["disposition"] != "pending" or entry["ref"].startswith("target:"):
            continue
        old = previous_by_ref.get(entry["ref"])
        if not old or old.get("disposition") not in {"included", "excluded"}:
            continue
        if old.get("sha256", "") != entry.get("sha256", ""):
            continue
        if old.get("path") != entry.get("path"):
            continue
        entry["disposition"] = old["disposition"]
        entry["source_id"] = str(old.get("source_id", ""))
        entry["reason"] = str(old.get("reason", ""))
        preserved += 1
    return preserved


def scope_errors(
    work: Path, sources: List[Dict[str, Any]], expected_scope: Dict[str, Any]
) -> Tuple[List[Dict[str, Any]], int]:
    path = work / "scope.json"
    if not path.is_file():
        return [{"code": "missing_scope_manifest", "path": str(path)}], 1
    scope = read_json(path)
    entries = scope.get("entries", []) if isinstance(scope, dict) else []
    if not isinstance(entries, list):
        return [{"code": "invalid_scope_manifest"}], 1
    errors = []
    for key in ("case_id", "task_sha256"):
        if scope.get(key, "") != expected_scope.get(key, ""):
            errors.append({"code": "stale_scope_manifest", "field": key})
    pending = []
    expected_entries = expected_scope.get("entries", [])
    expected_by_ref = {entry["ref"]: entry for entry in expected_entries}
    expected_refs = set(expected_by_ref)
    actual_by_ref = {}
    source_by_id = {source["source_id"]: source for source in sources}
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("ref"), str):
            errors.append({"code": "invalid_scope_entry", "index": index})
            continue
        ref = entry["ref"]
        if ref not in expected_refs:
            errors.append({"code": "unknown_scope_entry", "ref": ref})
            continue
        if ref in actual_by_ref:
            errors.append({"code": "duplicate_scope_entry", "ref": ref})
            continue
        actual_by_ref[ref] = entry
        disposition = entry.get("disposition")
        if disposition == "pending":
            pending.append(ref)
        elif disposition == "included":
            source_id = entry.get("source_id")
            if source_id not in source_by_id:
                errors.append({"code": "included_target_not_segmented", "ref": ref})
                continue
            expected = expected_by_ref[ref]
            source = source_by_id[source_id]
            if ref.startswith("target:"):
                bound = ref == f"target:{source_id}"
            elif ref.startswith("candidate:"):
                bound = bool(expected.get("sha256")) and expected["sha256"] == source["sha256"]
            else:
                bound = str(Path(expected["path"]).resolve()) == str(Path(source["path"]).resolve())
            if not bound:
                errors.append({"code": "scope_source_binding_mismatch", "ref": ref, "source_id": source_id})
        elif disposition == "excluded":
            if not str(entry.get("reason", "")).strip():
                errors.append({"code": "exclusion_reason_required", "ref": ref})
        else:
            errors.append({"code": "invalid_scope_disposition", "ref": ref})
    for ref in sorted(expected_refs - set(actual_by_ref)):
        errors.append({"code": "missing_scope_entry", "ref": ref})
    if pending:
        errors.append({"code": "scope_disposition_pending", "refs": pending})
    return errors, len(pending) + len(expected_refs - set(actual_by_ref))


def command_segment(args: argparse.Namespace) -> Dict[str, Any]:
    if not args.source:
        raise PolishError("At least one --source ID=PATH is required.")
    work = Path(args.work).resolve()
    sources = []
    all_units: List[Dict[str, Any]] = []
    seen = set()
    for index, raw in enumerate(args.source, 1):
        source_id, path = parse_source_argument(raw, index)
        if source_id in seen:
            raise PolishError(f"Duplicate source ID: {source_id}")
        seen.add(source_id)
        text = read_text(path)
        if not text.strip():
            raise PolishError(f"Source is empty: {path}")
        units = segment_source(source_id, path, text)
        sources.append({
            "source_id": source_id, "path": str(path), "characters": len(text),
            "units": len(units), "sha256": sha256_text(text),
        })
        all_units.extend(units)
    project = {"version": VERSION, "sources": sources, "units": all_units}
    write_json(work / "units.json", project)
    lines = [
        json.dumps({"unit_id": unit["unit_id"], "original": unit["original"]}, ensure_ascii=False)
        for unit in all_units
    ]
    write_text(work / "units.jsonl", "\n".join(lines) + "\n")
    brief_path = work / "brief.json"
    brief = read_json(brief_path) if brief_path.is_file() else {}
    case_id = str(brief.get("case_id", ""))
    scope_path = work / "scope.json"
    previous_scope = read_json(scope_path) if scope_path.is_file() else None
    scope = build_scope_manifest(work, sources, brief)
    preserved_decisions = preserve_scope_decisions(scope, previous_scope)
    write_json(scope_path, scope)
    write_json(work / "review-template.json", {
        "case_id": case_id,
        "reviewed_units": [],
        "changes": [],
        "terminology": [],
        "uncertainties": [],
        "semantic_audit": {},
        "allow_protected_changes": False,
        "field_values": {},
        "additional_artifacts": [],
    })
    return {
        "ok": True, "sources": len(sources), "blocks": len({u['block_id'] + u['source_id'] for u in all_units}),
        "scope_decisions_preserved": preserved_decisions,
        "units": len(all_units), "units_file": str(work / "units.jsonl"),
        "review_template": str(work / "review-template.json"),
        "scope_manifest": str(work / "scope.json"),
        "pending_scope_decisions": sum(entry["disposition"] == "pending" for entry in scope["entries"]),
        "coverage": "exact reconstruction of each selected source verified; full task scope requires scope.json review",
    }


MATH_PATTERNS = [
    LATEX_ENVIRONMENT_PATTERN,
    r"\$\$.*?\$\$", r"(?<!\\)\$(?!\$).*?(?<!\\)\$", r"\\\(.*?\\\)", r"\\\[.*?\\\]",
]
CITATION_PATTERN = rf"{LATEX_REFERENCE_COMMAND_PATTERN}|\[(?:\d+[\s,;:\-–—]*)+\]"
PANDOC_KEY_PATTERN = r"[A-Za-z0-9_](?:[A-Za-z0-9_:.#$%&+?<>~/-]*[A-Za-z0-9_])?"
PANDOC_CITATION_PATTERN = (
    rf"(?:\[[^\]\n]*-?@{PANDOC_KEY_PATTERN}[^\]\n]*\]"
    rf"|(?<![A-Za-z0-9_:.#$%&+?<>~/-])-?@{PANDOC_KEY_PATTERN})"
)
SCIENTIFIC_COMMAND_PATTERN = r"\\(?:SI|qty|unit|ce|ch)\s*(?:\[[^\]]*\]\s*)?\{[^{}]*\}(?:\s*\{[^{}]*\})?"
CROSSREF_PATTERN = r"(?:\b(?:Fig(?:ure)?s?|Tables?|Eq(?:uation)?s?|Sections?|Sec\.)\s*[A-Z]?\d+(?:\.\d+)*[A-Za-z]?|[图表式]\s*[A-Z]?\d+(?:\.\d+)*[A-Za-z]?)"
URL_PATTERN = r"https?://[^\s<>]+|\bdoi:\s*10\.\d{4,9}/[^\s<>]+"
UNIT = r"(?:%|‰|°[CF]?|ppm|ppb|ppt|mbar|bar|atm|Torr|torr|rpm|kg|mg|µg|μg|ng|km|cm|mm|µm|μm|nm|mL|µL|μL|dL|L|ms|min|kHz|MHz|GHz|Hz|kPa|MPa|GPa|Pa|kV|mV|kJ|MJ|eV|keV|MeV|mol|mmol|µM|μM|mM|nM|kDa|Da|[gmshK])(?![A-Za-z])"
NUMBER_PATTERN = rf"(?<![A-Za-z0-9_.])(?:[<>≤≥≈~±]\s*)?[+-]?(?:(?:\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?(?:\s*{UNIT})?(?![A-Za-z0-9_.])"
# Case-sensitive standalone symbols catch units that are not adjacent to a number.
# Single-letter forms are limited to symbols unlikely to be English articles.
STANDALONE_UNIT_PATTERN = r"(?-i:(?<![A-Za-z0-9_.])(?:%|‰|°[CF]?|ppm|ppb|ppt|mbar|bar|atm|Torr|torr|rpm|kg|mg|µg|μg|ng|km|cm|mm|µm|μm|nm|mL|µL|μL|dL|L|ms|min|kHz|MHz|GHz|Hz|kPa|MPa|GPa|Pa|kV|mV|kJ|MJ|eV|keV|MeV|mol|mmol|µM|μM|mM|nM|kDa|Da|[gmshK])(?![A-Za-z0-9_]))"
ELEMENT = r"(?:He|Li|Be|Ne|Na|Mg|Al|Si|Cl|Ar|Ca|Sc|Ti|Cr|Mn|Fe|Co|Ni|Cu|Zn|Ga|Ge|As|Se|Br|Kr|Rb|Sr|Zr|Nb|Mo|Tc|Ru|Rh|Pd|Ag|Cd|In|Sn|Sb|Te|Xe|Cs|Ba|La|Ce|Pr|Nd|Pm|Sm|Eu|Gd|Tb|Dy|Ho|Er|Tm|Yb|Lu|Hf|Ta|Re|Os|Ir|Pt|Au|Hg|Tl|Pb|Bi|Po|At|Rn|Fr|Ra|Ac|Th|Pa|Np|Pu|Am|Cm|Bk|Cf|Es|Fm|Md|No|Lr|Rf|Db|Sg|Bh|Hs|Mt|Ds|Rg|Cn|Nh|Fl|Mc|Lv|Ts|Og|H|B|C|N|O|F|P|S|K|V|Y|I|W|U)"
CHEMICAL_PATTERN = rf"(?-i:(?<![A-Za-z0-9])(?:(?:{ELEMENT}\d+)(?:{ELEMENT}\d*)*|(?:{ELEMENT}\d*){{2,}})(?![A-Za-z0-9]))"

CUES = {
    "negation": r"\b(?:not|no|never|neither|nor|without|cannot|fail(?:s|ed)?\s+to)\b|未观察到|未能|未见|没有|并非|不|未|无",
    "hedge": r"\b(?:may|might|could|possibly|potentially|approximately|about|around|suggest(?:s|ed)?|appear(?:s|ed)?|seem(?:s|ed)?|likely|unlikely|indicate(?:s|d)?)\b|可能|约|大约|提示|有望|似乎",
    "certainty": r"\b(?:prove[sd]?|demonstrate[sd]?|confirm(?:s|ed)?|establish(?:es|ed)?|show(?:s|ed|n)?|clearly|significant(?:ly)?)\b|证实|证明|表明|明确|显著",
    "causal_strong": r"\b(?:cause[sd]?|causing|lead(?:s|ing)?\s+to|result(?:s|ed)?\s+in|because|therefore|thus|hence)\b|导致|因此|由于|致使",
    "correlational": r"\b(?:associated\s+with|correlat(?:e|es|ed|ion)(?:\s+with)?)\b|相关|关联",
    "condition": r"\b(?:if|unless|provided\s+that)\b|如果|若|除非|条件下",
    "quantifier_scope": r"\b(?:all|some|none|each|every|most|few|several|only)\b|所有|部分|仅|只有|大多数|全部",
}


def pattern_tokens(text: str, pattern: str, flags: int = re.I) -> List[str]:
    return [match.group(0) for match in re.finditer(pattern, text, flags | re.S)]


def protected_differences(original: str, revised: str) -> List[Dict[str, Any]]:
    differences = []
    patterns = [("mathematics", pattern) for pattern in MATH_PATTERNS] + [
        ("latex_environment_tag", LATEX_ENVIRONMENT_TAG_PATTERN),
        ("citation_or_label", CITATION_PATTERN),
        ("pandoc_citation", PANDOC_CITATION_PATTERN),
        ("scientific_command", SCIENTIFIC_COMMAND_PATTERN),
        ("figure_table_crossref", CROSSREF_PATTERN),
        ("url_or_doi", URL_PATTERN),
        ("chemical_or_formula_token", CHEMICAL_PATTERN),
        ("number_or_unit", NUMBER_PATTERN),
        ("standalone_unit", STANDALONE_UNIT_PATTERN),
    ]
    for category, pattern in patterns:
        before_tokens = pattern_tokens(original, pattern)
        after_tokens = pattern_tokens(revised, pattern)
        # Ordered equality catches value swaps that a multiset comparison misses.
        if before_tokens != after_tokens:
            before = Counter(before_tokens)
            after = Counter(after_tokens)
            differences.append({
                "category": category,
                "missing_or_changed": sorted((before - after).elements()),
                "added_or_changed": sorted((after - before).elements()),
                "original_sequence": before_tokens,
                "revised_sequence": after_tokens,
            })
    return differences


CUE_EQUIVALENT_FORMS = {
    "suggests": "suggest", "suggested": "suggest",
    "appears": "appear", "appeared": "appear",
    "seems": "seem", "seemed": "seem",
    "indicates": "indicate", "indicated": "indicate",
    "proves": "prove", "proved": "prove",
    "demonstrates": "demonstrate", "demonstrated": "demonstrate",
    "confirms": "confirm", "confirmed": "confirm",
    "establishes": "establish", "established": "establish",
    "shows": "show", "showed": "show", "shown": "show",
    "significantly": "significant",
    "causes": "cause", "caused": "cause",
    "leads to": "lead to", "leading to": "lead to",
    "results in": "result in", "resulted in": "result in",
    "fails to": "fail to", "failed to": "fail to",
}


def normalized_cue(category: str, token: str) -> str:
    normalized = re.sub(r"\s+", " ", token.lower()).strip()
    if category == "correlational" and normalized.startswith("correlat"):
        return "correlation"
    return CUE_EQUIVALENT_FORMS.get(normalized, normalized)


def cue_matches(text: str) -> List[Dict[str, Any]]:
    matches = []
    for category, pattern in CUES.items():
        for match in re.finditer(pattern, text, re.I):
            token = match.group(0)
            matches.append({
                "category": category, "token": token,
                "normalized": normalized_cue(category, token),
                "start": match.start(), "end": match.end(),
            })
    return sorted(matches, key=lambda item: (item["start"], item["end"], item["category"]))


def cue_differences(
    original: str, revised: str, translation: bool = False
) -> Dict[str, Dict[str, Any]]:
    """Find cue replacements and cross-category scope reordering.

    Translation keeps cross-language count checks; literal cue identity cannot be
    compared across languages. Same-language edits also compare normalized token
    sequences, so replacing "some" with "all" cannot hide behind equal counts.
    """
    differences: Dict[str, Dict[str, Any]] = {}
    before_matches = cue_matches(original)
    after_matches = cue_matches(revised)
    for category, pattern in CUES.items():
        before = [item for item in before_matches if item["category"] == category]
        after = [item for item in after_matches if item["category"] == category]
        if translation:
            if len(before) != len(after):
                differences[category] = {
                    "original_count": len(before), "revised_count": len(after),
                }
            continue
        before_keys = [item["normalized"] for item in before]
        after_keys = [item["normalized"] for item in after]
        if before_keys != after_keys:
            differences[category] = {
                "original_count": len(before), "revised_count": len(after),
                "original_tokens": [item["token"] for item in before],
                "revised_tokens": [item["token"] for item in after],
                "original_normalized": before_keys, "revised_normalized": after_keys,
            }
    if not translation:
        before_order = [item["category"] for item in before_matches]
        after_order = [item["category"] for item in after_matches]
        if before_order != after_order:
            differences["cue_order"] = {
                "original_sequence": [
                    {"category": item["category"], "token": item["token"]}
                    for item in before_matches
                ],
                "revised_sequence": [
                    {"category": item["category"], "token": item["token"]}
                    for item in after_matches
                ],
                "involves_negation": "negation" in before_order + after_order,
            }
    return differences


def normalize_types(value: Any) -> List[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value]
    return []


def empty_value(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def unfilled_required_contract_errors(value: Dict[str, Any], contract: Any) -> List[Dict[str, Any]]:
    """Check required semantic presence independently of the assembly audit."""
    errors = []
    for required_path in required_paths(contract):
        required_value = value_at_path(value, required_path)
        if required_value is NO_VALUE or empty_value(required_value):
            leaf = re.sub(r"[^a-z0-9]", "", required_path.rsplit(".", 1)[-1].lower())
            if leaf not in {"uncertainties", "changes", "changelog", "terminology", "glossary"}:
                errors.append({"code": "unfilled_required_contract_field", "path": required_path})
    return errors


def normalized_contract_schema(contract: Any) -> Dict[str, Any]:
    if isinstance(contract, list):
        return {"type": "object", "properties": contract_properties(contract)}
    if not isinstance(contract, dict):
        return {}
    schema = copy.deepcopy(contract)
    if not isinstance(schema.get("properties"), dict):
        if isinstance(schema.get("fields"), (dict, list)):
            schema["properties"] = contract_properties(schema["fields"])
            schema.setdefault("type", "object")
        elif not is_schema(schema):
            schema = {"type": "object", "properties": contract_properties(contract)}
    return schema


def validate_schema_subset(value: Any, schema: Any, path: str = "") -> List[Dict[str, Any]]:
    """Validate the documented output-contract subset without dependencies."""
    if isinstance(schema, str) and schema in {"string", "text", "array", "list", "object", "map", "number", "integer", "boolean", "null"}:
        schema = {"type": schema}
    if not isinstance(schema, dict) or not schema:
        return []
    if not is_schema(schema) and not any(key in schema for key in ("$ref", "anyOf", "allOf", "oneOf", "not")):
        schema = {"type": "object", "properties": schema}
    errors = []
    location = path or "$"
    supported_keywords = {
        "type", "properties", "items", "required", "description", "default", "enum", "const",
        "additionalProperties", "$schema", "$id", "$ref", "title", "anyOf", "allOf", "oneOf", "not",
        "minLength", "maxLength", "pattern", "minItems", "maxItems", "uniqueItems",
        "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
        "minProperties", "maxProperties", "name", "field", "key", "optional", "example", "examples",
        "$defs", "definitions", "deprecated", "readOnly", "writeOnly",
    }
    for keyword in schema:
        if keyword not in supported_keywords:
            errors.append({"code": "unsupported_contract_keyword", "path": location, "keyword": keyword})
    for unsupported in ("$ref", "anyOf", "allOf", "oneOf", "not"):
        if unsupported in schema:
            errors.append({"code": "unsupported_contract_construct", "path": location, "construct": unsupported})
    if "const" in schema and value != schema["const"]:
        errors.append({"code": "contract_const_mismatch", "path": location})
    if isinstance(schema.get("enum"), list) and value not in schema["enum"]:
        errors.append({"code": "contract_enum_mismatch", "path": location})
    expected = schema.get("type")
    if isinstance(expected, list):
        if not any(not validate_schema_subset(value, {"type": item}, path) for item in expected):
            errors.append({"code": "contract_type_mismatch", "path": location, "expected": expected})
        expected = None
    type_checks = {
        "string": lambda item: isinstance(item, str), "text": lambda item: isinstance(item, str),
        "object": lambda item: isinstance(item, dict), "map": lambda item: isinstance(item, dict),
        "array": lambda item: isinstance(item, list), "list": lambda item: isinstance(item, list),
        "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "boolean": lambda item: isinstance(item, bool), "null": lambda item: item is None,
    }
    if expected in type_checks and not type_checks[expected](value):
        errors.append({"code": "contract_type_mismatch", "path": location, "expected": expected})
        return errors
    if isinstance(value, str):
        for keyword, comparison in (("minLength", lambda n, limit: n >= limit), ("maxLength", lambda n, limit: n <= limit)):
            if keyword in schema and isinstance(schema[keyword], int) and not comparison(len(value), schema[keyword]):
                errors.append({"code": "contract_length_violation", "path": location, "constraint": keyword, "limit": schema[keyword]})
        if "pattern" in schema:
            try:
                if not re.search(schema["pattern"], value):
                    errors.append({"code": "contract_pattern_violation", "path": location, "pattern": schema["pattern"]})
            except (re.error, TypeError):
                errors.append({"code": "invalid_contract_pattern", "path": location})
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        for keyword, comparison in (
            ("minimum", lambda n, limit: n >= limit), ("maximum", lambda n, limit: n <= limit),
            ("exclusiveMinimum", lambda n, limit: n > limit), ("exclusiveMaximum", lambda n, limit: n < limit),
        ):
            if keyword in schema:
                limit = schema[keyword]
                if not isinstance(limit, (int, float)) or isinstance(limit, bool) or not comparison(value, limit):
                    errors.append({"code": "contract_numeric_violation", "path": location, "constraint": keyword, "limit": limit})
        if "multipleOf" in schema:
            divisor = schema["multipleOf"]
            if not isinstance(divisor, (int, float)) or isinstance(divisor, bool) or divisor <= 0 or not math.isclose(value / divisor, round(value / divisor)):
                errors.append({"code": "contract_multiple_violation", "path": location})
    if isinstance(value, list):
        for keyword, comparison in (("minItems", lambda n, limit: n >= limit), ("maxItems", lambda n, limit: n <= limit)):
            if keyword in schema and isinstance(schema[keyword], int) and not comparison(len(value), schema[keyword]):
                errors.append({"code": "contract_item_count_violation", "path": location, "constraint": keyword})
        if schema.get("uniqueItems") is True:
            serialized = [json.dumps(item, ensure_ascii=False, sort_keys=True, allow_nan=False) for item in value]
            if len(serialized) != len(set(serialized)):
                errors.append({"code": "contract_unique_items_violation", "path": location})
        if isinstance(schema.get("items"), list):
            errors.append({"code": "unsupported_contract_construct", "path": location, "construct": "tuple items"})
    if isinstance(value, dict):
        for keyword, comparison in (("minProperties", lambda n, limit: n >= limit), ("maxProperties", lambda n, limit: n <= limit)):
            if keyword in schema and isinstance(schema[keyword], int) and not comparison(len(value), schema[keyword]):
                errors.append({"code": "contract_property_count_violation", "path": location, "constraint": keyword})
        properties = schema.get("properties", {})
        if not isinstance(properties, dict):
            properties = {}
        required = schema.get("required", [])
        if isinstance(required, list):
            for key in required:
                if isinstance(key, str) and key not in value:
                    errors.append({"code": "missing_required_contract_field", "path": f"{path}.{key}" if path else key})
        if schema.get("additionalProperties") is False:
            for key in value:
                # Harbor requires case_id even when a strict author schema omits it.
                if key not in properties and not (not path and key == "case_id"):
                    errors.append({"code": "additional_contract_field", "path": f"{path}.{key}" if path else key})
        elif isinstance(schema.get("additionalProperties"), dict):
            for key in value:
                if key not in properties:
                    child_path = f"{path}.{key}" if path else key
                    errors.extend(validate_schema_subset(value[key], schema["additionalProperties"], child_path))
        for key, child_schema in properties.items():
            if key in value:
                child_path = f"{path}.{key}" if path else key
                errors.extend(validate_schema_subset(value[key], child_schema, child_path))
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            errors.extend(validate_schema_subset(item, schema["items"], f"{location}[{index}]"))
    return errors


def merge_dict(target: Dict[str, Any], extra: Dict[str, Any]) -> None:
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            merge_dict(target[key], value)
        else:
            target[key] = copy.deepcopy(value)


def resolve_uses(value: Any, canonical: Dict[str, Any]) -> Any:
    """Resolve small field-value references without recopying generated text."""
    if isinstance(value, list):
        return [resolve_uses(item, canonical) for item in value]
    if not isinstance(value, dict):
        return copy.deepcopy(value)
    if "$use" in value:
        if set(value) != {"$use"} or not isinstance(value["$use"], str):
            raise PolishError('A reference must be an object of the form {"$use":"canonical.path"}.')
        current: Any = canonical
        for part in value["$use"].split("."):
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                raise PolishError(f"Unknown field_values reference: {value['$use']}")
        return copy.deepcopy(current)
    return {key: resolve_uses(child, canonical) for key, child in value.items()}


def canonical_alias(key: str, current: Any, canonical: Dict[str, Any]) -> Any:
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    aliases = {
        "caseid": "case_id", "status": "status", "runstatus": "status",
        "polishedtext": "polished_text", "revisedtext": "polished_text",
        "editedtext": "polished_text", "correctedtext": "polished_text",
        "improvedtext": "polished_text", "outputtext": "polished_text",
        "polishedcontent": "polished_text", "revisedcontent": "polished_text",
        "polishedmanuscript": "polished_text", "revisedmanuscript": "polished_text",
        "editedmanuscript": "polished_text", "mainresulttext": "polished_text",
        "polishedtexts": "polished_texts", "revisedtexts": "polished_texts",
        "originaltext": "original_text", "originaltexts": "original_texts",
        "sourcetext": "original_text",
        "changelog": "change_log", "changes": "change_log", "editlog": "change_log",
        "edits": "change_log", "revisionlog": "change_log", "revisions": "change_log",
        "modificationrecords": "change_log", "sentencechanges": "change_log",
        "sources": "source_map", "sourcemap": "source_map", "sourcemapping": "source_map",
        "evidence": "source_map", "evidencemap": "source_map", "provenance": "source_map",
        "factsourcemapping": "source_map", "uncertainties": "uncertainties",
        "uncertainty": "uncertainties", "ambiguities": "uncertainties",
        "humanreview": "uncertainties", "limitations": "uncertainties",
        "terminology": "terminology", "glossary": "terminology",
        "termtable": "terminology", "terminologytable": "terminology",
        "artifacts": "artifacts", "outputfiles": "artifacts",
        "audit": "audit", "validation": "audit", "qualityaudit": "audit",
        "reviewedunits": "reviewed_units", "language": "language", "genre": "genre",
    }
    name = aliases.get(normalized)
    if name is None or name not in canonical:
        return NO_VALUE
    value = canonical[name]
    if name == "polished_text" and isinstance(current, dict):
        return canonical.get("polished_texts", NO_VALUE)
    if name == "polished_text" and not isinstance(current, str):
        return NO_VALUE
    if name == "original_text" and not isinstance(current, str):
        return NO_VALUE
    if name in {"polished_texts", "original_texts"} and not isinstance(current, dict):
        return NO_VALUE
    if name in {"change_log", "uncertainties", "terminology", "reviewed_units"} and not isinstance(current, list):
        return NO_VALUE
    if name in {"audit"} and not isinstance(current, dict):
        return NO_VALUE
    if name in {"case_id", "status", "language", "genre"} and not isinstance(current, (str, type(None))):
        return NO_VALUE
    return copy.deepcopy(value)


def autofill(result: Any, canonical: Dict[str, Any], used: set) -> None:
    """Fill root-level known fields; nested fields require explicit $use paths.

    Recursive name matching corrupts unrelated nested fields such as a section's
    own status or a bilingual record's language. Root-only mapping avoids that
    ambiguity while retaining explicit references for nested deliverables.
    """
    if not isinstance(result, dict):
        return
    for key in list(result):
        value = canonical_alias(key, result[key], canonical)
        if value is not NO_VALUE:
            result[key] = value
            used.add(re.sub(r"[^a-z0-9]", "", key.lower()))


def strict_root(contract: Any) -> bool:
    return isinstance(contract, dict) and contract.get("additionalProperties") is False


def assemble_source(source_id: str, units: List[Dict[str, Any]], changes: Dict[str, Dict[str, Any]]) -> str:
    return "".join(
        unit["before"] + changes.get(unit["unit_id"], {}).get("revised", unit["original"]) + unit["after"]
        for unit in units if unit["source_id"] == source_id
    )


def artifact_record(path: Path, output: Path, media_type: str) -> Dict[str, Any]:
    return {
        "path": str(path.relative_to(output)), "media_type": media_type,
        "bytes": path.stat().st_size, "sha256": sha256_file(path),
    }


def safe_output_artifact(output: Path, raw_path: Any) -> Path:
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise PolishError("Artifact path must be a nonempty output-relative string.")
    relative = Path(raw_path)
    if relative.is_absolute() or ".." in relative.parts:
        raise PolishError(f"Artifact path must stay under the output directory: {raw_path}")
    path = (output / relative).resolve()
    try:
        path.relative_to(output.resolve())
    except ValueError as exc:
        raise PolishError(f"Artifact path escapes the output directory: {raw_path}") from exc
    return path


def additional_artifact_records(
    review: Dict[str, Any], output: Path, errors: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    raw_records = review.get("additional_artifacts", [])
    if not isinstance(raw_records, list):
        errors.append({"code": "invalid_additional_artifacts", "expected": "a list"})
        return []
    media_types = {
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".pdf": "application/pdf", ".png": "image/png",
        ".md": "text/markdown", ".txt": "text/plain", ".tex": "text/x-tex",
        ".json": "application/json",
    }
    records = []
    seen = set()
    for index, item in enumerate(raw_records):
        if isinstance(item, str):
            item = {"path": item}
        if not isinstance(item, dict):
            errors.append({"code": "invalid_additional_artifact", "index": index})
            continue
        try:
            path = safe_output_artifact(output, item.get("path"))
        except PolishError as exc:
            errors.append({"code": "invalid_additional_artifact_path", "index": index, "issue": str(exc)})
            continue
        relative = str(path.relative_to(output.resolve()))
        if relative in seen:
            errors.append({"code": "duplicate_additional_artifact", "path": relative})
            continue
        seen.add(relative)
        if not path.is_file():
            errors.append({"code": "missing_additional_artifact", "path": relative})
            continue
        media_type = item.get("media_type") or media_types.get(path.suffix.lower(), "application/octet-stream")
        if not isinstance(media_type, str) or not media_type.strip():
            errors.append({"code": "invalid_additional_artifact_media_type", "path": relative})
            continue
        record = artifact_record(path, output.resolve(), media_type)
        if "role" in item:
            if not isinstance(item["role"], str) or not item["role"].strip():
                errors.append({"code": "invalid_additional_artifact_role", "path": relative})
            else:
                record["role"] = item["role"]
        records.append(record)
    return records


def edit_metrics(original: str, revised: str) -> Dict[str, Any]:
    metrics: Dict[str, Any] = {
        "original_characters": len(original), "revised_characters": len(revised),
    }
    if len(original) * len(revised) <= 1_000_000:
        ratio = difflib.SequenceMatcher(None, original, revised, autojunk=False).ratio()
        metrics.update(similarity_ratio=round(ratio, 4), metric_status="computed")
    else:
        metrics.update(similarity_ratio=None, metric_status="skipped_large_unit")
    return metrics


def literal_term_count(text: str, term: str) -> int:
    if not term:
        return 0
    boundary = r"(?<![A-Za-z0-9_])" if term[0].isascii() and term[0].isalnum() else ""
    end_boundary = r"(?![A-Za-z0-9_])" if term[-1].isascii() and term[-1].isalnum() else ""
    return len(re.findall(boundary + re.escape(term) + end_boundary, text))


def terminology_occurrence_audit(
    terminology: List[Dict[str, Any]], original_texts: Dict[str, str], polished_texts: Dict[str, str]
) -> List[Dict[str, Any]]:
    """Heuristic occurrence counts support, but never replace, contextual review."""
    records = []
    original = "\n".join(original_texts.values())
    polished = "\n".join(polished_texts.values())
    for index, term in enumerate(terminology):
        if not isinstance(term, dict) or term.get("status") == "unresolved":
            continue
        source_term = str(term.get("source_term", "")).strip()
        preferred = str(term.get("preferred", "")).strip()
        if not source_term or not preferred:
            continue
        source_before = literal_term_count(original, source_term)
        preferred_before = literal_term_count(original, preferred)
        source_after = literal_term_count(polished, source_term)
        preferred_after = literal_term_count(polished, preferred)
        if source_before == 0 and preferred_before == 0:
            status = "not_observed_in_selected_source"
        elif source_term == preferred:
            status = "consistent" if preferred_after >= preferred_before else "review"
        else:
            expected_preferred = source_before + preferred_before
            status = "consistent" if source_after == 0 and preferred_after >= expected_preferred else "review"
        records.append({
            "index": index, "source_term": source_term, "preferred": preferred,
            "context": str(term.get("context", "")),
            "original_source_term_count": source_before,
            "original_preferred_count": preferred_before,
            "polished_source_term_count": source_after,
            "polished_preferred_count": preferred_after,
            "status": status,
        })
    return records


def command_assemble(args: argparse.Namespace) -> Dict[str, Any]:
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    project = read_json(work / "units.json")
    brief = read_json(work / "brief.json") if (work / "brief.json").is_file() else {}
    expected_scope = build_scope_manifest(work, project.get("sources", []), brief)
    review_path = Path(args.review).resolve() if args.review else work / "review.json"
    review = read_json(review_path)
    if not isinstance(review, dict):
        raise PolishError("review.json must contain an object.")
    units = project.get("units", [])
    unit_map = {unit["unit_id"]: unit for unit in units}
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    reviewed_raw = review.get("reviewed_units", [])
    if not isinstance(reviewed_raw, list):
        raise PolishError("reviewed_units must be a list of unit IDs.")
    reviewed = set()
    for unit_id in reviewed_raw:
        if not isinstance(unit_id, str) or unit_id not in unit_map:
            errors.append({"code": "unknown_reviewed_unit", "unit_id": unit_id})
        elif unit_id in reviewed:
            warnings.append({"code": "duplicate_reviewed_unit", "unit_id": unit_id})
        else:
            reviewed.add(unit_id)
    missing = [unit_id for unit_id in unit_map if unit_id not in reviewed]
    if missing:
        errors.append({"code": "unreviewed_units", "unit_ids": missing})
    scope_validation_errors, pending_scope_count = scope_errors(work, project.get("sources", []), expected_scope)
    errors.extend(scope_validation_errors)
    raw_changes = review.get("changes", [])
    if not isinstance(raw_changes, list):
        raise PolishError("changes must be a list.")
    changes: Dict[str, Dict[str, Any]] = {}
    change_log = []
    protected_issues = []
    semantic_issues = []
    withheld_units = set()
    for index, item in enumerate(raw_changes):
        if not isinstance(item, dict):
            errors.append({"code": "invalid_change", "index": index, "issue": "change must be an object"})
            continue
        unit_id = item.get("unit_id")
        if not isinstance(unit_id, str) or unit_id not in unit_map:
            errors.append({"code": "unknown_change_unit", "index": index, "unit_id": unit_id})
            continue
        if unit_id in changes:
            errors.append({"code": "duplicate_change", "unit_id": unit_id})
            continue
        unit = unit_map[unit_id]
        original = unit["original"]
        supplied_original = item.get("original", original)
        revised = item.get("revised")
        if supplied_original != original:
            errors.append({"code": "original_mismatch", "unit_id": unit_id})
            continue
        if not isinstance(revised, str) or (not revised and not item.get("deletion_justified")):
            errors.append({"code": "invalid_revised_text", "unit_id": unit_id})
            continue
        if revised == original:
            errors.append({"code": "unchanged_listed_as_change", "unit_id": unit_id})
            continue
        if unit_id not in reviewed:
            errors.append({"code": "changed_but_not_reviewed", "unit_id": unit_id})
        types = normalize_types(item.get("change_types", item.get("change_type")))
        reason = item.get("reason")
        if not types or any(kind not in CHANGE_TYPES for kind in types):
            errors.append({"code": "invalid_change_types", "unit_id": unit_id, "allowed": sorted(CHANGE_TYPES)})
        if not isinstance(reason, str) or len(reason.strip()) < 4:
            errors.append({"code": "missing_specific_reason", "unit_id": unit_id})
        source_refs = item.get("source_refs", [unit_id])
        if not isinstance(source_refs, list) or not source_refs or any(not isinstance(ref, str) or not ref.strip() for ref in source_refs):
            errors.append({"code": "invalid_source_refs", "unit_id": unit_id, "expected": "nonempty list of nonempty strings"})
            source_refs = [unit_id]
        token_diff = protected_differences(original, revised)
        if token_diff:
            protected_issue = {"unit_id": unit_id, "differences": token_diff}
            protected_issues.append(protected_issue)
            justification = item.get("protected_change_justification")
            authorized = (
                review.get("allow_protected_changes") is True and isinstance(justification, dict)
                and all(isinstance(justification.get(key), str) and justification[key].strip()
                        for key in ("task_requirement", "evidence_ref", "reason"))
            )
            if authorized:
                protected_issue["status"] = "authorized_by_task_and_evidence"
                protected_issue["justification"] = justification
                warnings.append({"code": "authorized_protected_content_change", "unit_id": unit_id})
            else:
                protected_issue["status"] = "rejected"
                withheld_units.add(unit_id)
                errors.append({"code": "protected_content_changed", "unit_id": unit_id, "differences": token_diff})
        translation_mode = "translation" in types
        cue_diff = cue_differences(original, revised, translation=translation_mode)
        if cue_diff:
            note = item.get("semantic_note", "")
            note_valid = isinstance(note, str) and bool(note.strip())
            negation_changed = "negation" in cue_diff or cue_diff.get("cue_order", {}).get("involves_negation", False)
            issue_status = "rejected" if negation_changed else "reviewed" if note_valid else "needs_review"
            issue = {
                "unit_id": unit_id, "differences": cue_diff,
                "status": issue_status, "translation_mode": translation_mode,
                "semantic_note": note if isinstance(note, str) else "",
            }
            semantic_issues.append(issue)
            if issue_status != "reviewed":
                withheld_units.add(unit_id)
            if negation_changed:
                errors.append({"code": "negation_scope_changed", "unit_id": unit_id, "differences": cue_diff})
            elif not note_valid:
                errors.append({"code": "semantic_review_required", "unit_id": unit_id, "differences": cue_diff})
        metrics = edit_metrics(original, revised)
        if (
            metrics["similarity_ratio"] is not None and metrics["similarity_ratio"] < 0.35
            and min(len(original), len(revised)) >= 40 and not translation_mode
        ):
            warnings.append({
                "code": "large_nontranslation_rewrite", "unit_id": unit_id,
                "similarity_ratio": metrics["similarity_ratio"],
            })
        record = {
            "unit_id": unit_id,
            "source_id": unit["source_id"],
            "edit_metrics": metrics,
            "location": {
                "source_path": unit["source_path"], "block_id": unit["block_id"],
                "sentence": unit["sentence"], "block_start": unit["block_start"],
                "block_end": unit["block_end"], "original_sha256": unit["sha256"],
            },
            "original": original,
            "revised": revised,
            "change_types": types,
            "reason": reason if isinstance(reason, str) else "",
            "source_refs": source_refs,
            "application_status": "withheld_original_retained" if unit_id in withheld_units else "applied",
        }
        if token_diff and protected_issues[-1].get("status") == "authorized_by_task_and_evidence":
            record["protected_change_justification"] = protected_issues[-1]["justification"]
        if cue_diff:
            record["semantic_review"] = issue
        if unit_id not in withheld_units:
            changes[unit_id] = {"revised": revised}
        change_log.append(record)
    terminology = review.get("terminology", [])
    if not isinstance(terminology, list):
        raise PolishError("terminology must be a list.")
    term_choices: Dict[Tuple[str, str], str] = {}
    for index, term in enumerate(terminology):
        if not isinstance(term, dict) or not str(term.get("source_term", "")).strip():
            errors.append({"code": "invalid_terminology_record", "index": index})
            continue
        if not str(term.get("preferred", "")).strip() and term.get("status") != "unresolved":
            errors.append({"code": "missing_preferred_term", "index": index})
        if not str(term.get("source_ref", "")).strip():
            errors.append({"code": "missing_terminology_source_ref", "index": index})
        if term.get("status", "resolved") not in {"resolved", "unresolved"}:
            errors.append({"code": "invalid_terminology_status", "index": index})
        key = (term["source_term"], str(term.get("context", "")))
        preferred = str(term.get("preferred", ""))
        if key in term_choices and term_choices[key] != preferred:
            errors.append({"code": "terminology_conflict", "source_term": key[0], "context": key[1]})
        term_choices[key] = preferred
    uncertainties = review.get("uncertainties", [])
    if not isinstance(uncertainties, list):
        raise PolishError("uncertainties must be a list.")
    for index, uncertainty in enumerate(uncertainties):
        if not isinstance(uncertainty, dict) or not str(uncertainty.get("issue", "")).strip():
            errors.append({"code": "invalid_uncertainty", "index": index})
    semantic_audit = review.get("semantic_audit", {})
    required_semantic = {"hedging", "negation", "causality", "scope", "citations", "numbers_units"}
    if not isinstance(semantic_audit, dict) or any(not str(semantic_audit.get(key, "")).strip() for key in required_semantic):
        errors.append({"code": "incomplete_global_semantic_audit", "required": sorted(required_semantic)})
    blocking_uncertainty = any(isinstance(item, dict) and item.get("blocking") is True for item in uncertainties)
    status = "complete" if not errors and not blocking_uncertainty else "partial"

    output.mkdir(parents=True, exist_ok=True)
    sources = project.get("sources", [])
    polished_texts = {}
    original_texts = {}
    polished_paths = {}
    for source in sources:
        source_id = source["source_id"]
        source_units = [unit for unit in units if unit["source_id"] == source_id]
        polished = assemble_source(source_id, source_units, changes)
        original = assemble_source(source_id, source_units, {})
        polished_texts[source_id] = polished
        original_texts[source_id] = original
        if sha256_text(original) != source.get("sha256"):
            errors.append({"code": "source_hash_mismatch", "source_id": source_id})
            status = "partial"
        suffix = Path(source["path"]).suffix.lower()
        if suffix not in {".md", ".markdown", ".txt", ".tex"}:
            suffix = ".md"
        path = output / (f"polished{suffix}" if len(sources) == 1 else f"polished/{source_id}{suffix}")
        write_text(path, polished)
        polished_paths[source_id] = path
    single_id = sources[0]["source_id"] if len(sources) == 1 else None
    terminology_occurrences = terminology_occurrence_audit(terminology, original_texts, polished_texts)
    for term_audit in terminology_occurrences:
        if term_audit["status"] == "review":
            warnings.append({
                "code": "terminology_occurrence_review", "index": term_audit["index"],
                "source_term": term_audit["source_term"], "preferred": term_audit["preferred"],
            })
    source_map = [{
        "unit_id": unit["unit_id"], "source_id": unit["source_id"],
        "source_path": unit["source_path"], "source_sha256": next(
            (source["sha256"] for source in sources if source["source_id"] == unit["source_id"]), ""
        ),
        "block_id": unit["block_id"], "sentence": unit["sentence"],
        "block_start": unit["block_start"], "block_end": unit["block_end"],
        "original_sha256": unit["sha256"], "original": unit["original"],
    } for unit in units]
    status = "complete" if not errors and not blocking_uncertainty else "partial"
    audit = {
        "skill_version": VERSION,
        "status": status,
        "source_unit_count": len(units),
        "reviewed_unit_count": len(reviewed.intersection(unit_map)),
        "change_count": len(change_log),
        "applied_change_count": len(changes),
        "withheld_unit_ids": sorted(withheld_units),
        "coverage_complete": not missing and not scope_validation_errors,
        "scope_pending_count": pending_scope_count,
        "recognized_protected_content_preserved": not protected_issues,
        "protected_content_issues": protected_issues,
        "semantic_cue_issues": semantic_issues,
        "terminology_occurrences": terminology_occurrences,
        "terminology_occurrence_review_required": any(
            item["status"] == "review" for item in terminology_occurrences
        ),
        "global_semantic_audit": semantic_audit,
        "errors": errors,
        "warnings": warnings,
        "note": "Only listed constraints are checked. Ordered recognized-token checks and cue counts do not prove linguistic, scientific, or complete semantic correctness.",
    }
    write_json(output / "change_log.json", change_log)
    write_json(output / "source_map.json", source_map)
    change_lines = ["# 逐句修改说明 / Sentence-level change log", ""]
    if not change_log:
        change_lines.append("No changes recorded; all source units were reviewed." if not missing else "No changes recorded; review is incomplete.")
    for record in change_log:
        change_lines.extend([
            f"## {record['unit_id']}", "",
            f"- Original: {record['original']}",
            f"- Revised: {record['revised']}",
            f"- Types: {', '.join(record['change_types'])}",
            f"- Edit similarity: {record['edit_metrics']['similarity_ratio']} ({record['edit_metrics']['metric_status']})",
            f"- Reason: {record['reason']}",
            f"- Source refs: {', '.join(record['source_refs'])}",
            f"- Application: {record['application_status']}", "",
        ])
    write_text(output / "changes.md", "\n".join(change_lines) + "\n")
    base_artifact_paths = [
        (output / "change_log.json", "application/json"),
        (output / "source_map.json", "application/json"),
        (output / "changes.md", "text/markdown"),
    ] + [
        (path, "text/x-tex" if path.suffix == ".tex" else "text/plain" if path.suffix == ".txt" else "text/markdown")
        for path in polished_paths.values()
    ]
    additional_artifacts = additional_artifact_records(review, output, errors)
    template_path = work / "result-template.json"
    template = read_json(template_path) if template_path.is_file() else {"case_id": review.get("case_id", "")}
    case_id = str(brief.get("case_id", review.get("case_id", "")))
    contract = read_json(work / "output_contract.json") if (work / "output_contract.json").is_file() else {}
    canonical = {
        "case_id": case_id, "status": status,
        "polished_texts": polished_texts,
        "original_texts": original_texts,
        "change_log": change_log, "source_map": source_map,
        "uncertainties": uncertainties, "terminology": terminology,
        "artifacts": [artifact_record(path, output, media) for path, media in base_artifact_paths] + additional_artifacts,
        "audit": audit,
        "reviewed_units": sorted(reviewed.intersection(unit_map)),
        "language": review.get("language", ""), "genre": review.get("genre", ""),
    }
    if single_id:
        canonical["polished_text"] = polished_texts[single_id]
        canonical["original_text"] = original_texts[single_id]
    field_values = review.get("field_values", {})
    if not isinstance(field_values, dict):
        raise PolishError("field_values must be an object.")

    def build_result() -> Dict[str, Any]:
        built = copy.deepcopy(template)
        used = set()
        autofill(built, canonical, used)
        merge_dict(built, resolve_uses(field_values, canonical))
        # Generated canonical fields have one writer; literal values cannot overwrite them.
        autofill(built, canonical, used)
        built["case_id"] = case_id
        if not strict_root(contract):
            defaults = {
                "status": canonical["status"], "change_log": change_log, "source_map": source_map,
                "uncertainties": uncertainties, "terminology": terminology,
                "artifacts": canonical["artifacts"], "audit": audit,
            }
            defaults["polished_text" if single_id else "polished_texts"] = (
                polished_texts[single_id] if single_id else polished_texts
            )
            for key, value in defaults.items():
                if key not in built:
                    built[key] = copy.deepcopy(value)
        if not strict_root(contract) or "status" in built:
            built["status"] = canonical["status"]
        return built

    # Validate before finalizing the audit so late errors cannot disappear.
    result = build_result()
    errors.extend(unfilled_required_contract_errors(result, contract))
    errors.extend(validate_schema_subset(result, normalized_contract_schema(contract)))
    status = "complete" if not errors and not blocking_uncertainty else "partial"
    audit["status"] = status
    audit["errors"] = errors
    audit["additional_artifacts"] = additional_artifacts
    canonical["status"] = status
    write_json(output / "audit.json", audit)
    all_artifact_paths = base_artifact_paths + [(output / "audit.json", "application/json")]
    canonical["artifacts"] = (
        [artifact_record(path, output, media) for path, media in all_artifact_paths]
        + additional_artifacts
    )
    result = build_result()
    write_json(output / "result.json", result)
    return {
        "ok": status == "complete" and not errors, "status": status, "case_id": case_id,
        "source_units": len(units), "reviewed_units": len(reviewed.intersection(unit_map)),
        "changes": len(change_log), "errors": len(errors), "warnings": len(warnings),
        "result": str(output / "result.json"), "audit": str(output / "audit.json"),
    }


def command_verify(args: argparse.Namespace) -> Dict[str, Any]:
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    result_path = output / "result.json"
    result = read_json(result_path)
    errors = []
    if not isinstance(result, dict):
        raise PolishError("result.json must contain an object.")
    brief = read_json(work / "brief.json") if (work / "brief.json").is_file() else {}
    expected_id = str(brief.get("case_id", ""))
    if result.get("case_id") != expected_id or not expected_id:
        errors.append({"code": "case_id_mismatch", "expected": expected_id, "actual": result.get("case_id")})
    template = read_json(work / "result-template.json") if (work / "result-template.json").is_file() else {}
    for key in template:
        if key not in result:
            errors.append({"code": "missing_contract_field", "field": key})
    contract = read_json(work / "output_contract.json") if (work / "output_contract.json").is_file() else {}
    errors.extend(unfilled_required_contract_errors(result, contract))
    errors.extend(validate_schema_subset(result, normalized_contract_schema(contract)))
    audit = read_json(output / "audit.json") if (output / "audit.json").is_file() else {}
    if result.get("status") == "complete" and audit.get("errors"):
        errors.append({"code": "complete_despite_audit_errors"})
    artifacts = result.get("artifacts", [])
    if isinstance(artifacts, list):
        for item in artifacts:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                errors.append({"code": "invalid_artifact_record"})
                continue
            try:
                path = safe_output_artifact(output, item["path"])
            except PolishError as exc:
                errors.append({"code": "invalid_artifact_path", "path": item["path"], "issue": str(exc)})
                continue
            if not path.is_file():
                errors.append({"code": "missing_artifact", "path": item["path"]})
            elif item.get("sha256") and sha256_file(path) != item["sha256"]:
                errors.append({"code": "artifact_hash_mismatch", "path": item["path"]})
    content_audit_ok = bool(audit) and not audit.get("errors")
    effective_status = result.get("status", audit.get("status"))
    return {
        "ok": not errors and content_audit_ok and effective_status == "complete",
        "structurally_valid": not errors,
        "content_audit_ok": content_audit_ok,
        "status": effective_status, "errors": errors,
        "result": str(result_path),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="Read case/contract and save an honest partial result immediately.")
    init.add_argument("--case", default="/input/case.json")
    init.add_argument("--task", default="/input/task.md")
    init.add_argument("--input-dir")
    init.add_argument("--work", default="/app/work")
    init.add_argument("--output", default="/app/output")
    init.set_defaults(func=command_init)
    segment = sub.add_parser("segment", help="Create stable, exactly reconstructable source sentence units.")
    segment.add_argument("--work", default="/app/work")
    segment.add_argument("--source", action="append", help="SOURCE_ID=UTF8_PATH; repeat for multiple targets.")
    segment.set_defaults(func=command_segment)
    assemble = sub.add_parser("assemble", help="Audit decisions, assemble full text, and fill result.json.")
    assemble.add_argument("--work", default="/app/work")
    assemble.add_argument("--output", default="/app/output")
    assemble.add_argument("--review", help="Default: /app/work/review.json")
    assemble.set_defaults(func=command_assemble)
    verify = sub.add_parser("verify", help="Verify final JSON fields, case ID, and artifact hashes.")
    verify.add_argument("--work", default="/app/work")
    verify.add_argument("--output", default="/app/output")
    verify.set_defaults(func=command_verify)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        result = args.func(args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except PolishError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    except OSError as exc:
        print(json.dumps({"ok": False, "error": f"File operation failed: {exc}"}, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    sys.exit(main())
