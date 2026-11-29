#!/usr/bin/env python3
"""Evidence-constrained citation integration and bidirectional numbering sync.

Usage: see SKILL.md. Standard library only; DOCX rendering uses installed tools.
"""
from __future__ import annotations

import argparse
import copy
import difflib
import io
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from contract import (case_identifier, contract_properties, finalise_result,
                      initialise_result, load_json, save_json)
from library import (FIELDS, as_bibtex, build_works, duplicate_decisions, first_author,
                     format_reference, looks_like_library, norm_title, normalize_doi,
                     parse_json_library, parse_library, public_work, read_text, valid_doi)

TOKEN_RE = re.compile("\ue000(\\d+)\ue001")
REF_HEADING = re.compile(r"^(#{1,6})[ \t]+(?:\d+(?:\.\d+)*[.)]?\s+)?(references|bibliography|works cited|参考文献|引用文献)\s*#*\s*$|^(?:\d+(?:\.\d+)*[.)]?\s+)?(references|bibliography|works cited|参考文献|引用文献)\s*$", re.I)
APPENDIX_HEADING = re.compile(r"^(?:#{1,6}\s+)?(?:\d+(?:\.\d+)*[.)]?\s+)?(?:appendix|appendices|supplementary|acknowledg(?:e)?ments?|funding|author contributions|declarations?|conflicts? of interest|data availability|附录|补充材料|致谢|基金项目|作者贡献|数据可用性)(?:\s|$)", re.I)


def dump(path: Path, value: Any) -> None:
    save_json(path, value)


def text_of(path: Path) -> str:
    return read_text(path)


def docx_paragraphs(path: Path) -> tuple[ET.Element, list[ET.Element], list[str], bytes]:
    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml")
    root = ET.fromstring(xml)
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs = [p for p in root.iter(ns + "p")]
    texts = ["".join(t.text or "" for t in p.iter(ns + "t")) for p in paragraphs]
    return root, paragraphs, texts, xml


def read_manuscript(path: Path) -> tuple[str, str]:
    if path.suffix.casefold() == ".docx":
        try:
            _, _, texts, _ = docx_paragraphs(path)
        except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
            raise ValueError(f"Invalid or unsupported DOCX: {exc}") from exc
        return "\n\n".join(texts), "docx"
    if path.suffix.casefold() not in {".md", ".markdown", ".txt"}:
        raise ValueError("Supported manuscript formats: .md, .markdown, .txt, .docx")
    return text_of(path), "markdown" if path.suffix.casefold() != ".txt" else "text"


def locate_reference_section(text: str) -> dict[str, Any] | None:
    lines = text.splitlines(keepends=True)
    offsets, pos = [], 0
    for line in lines:
        offsets.append(pos)
        pos += len(line)
    candidates = []
    for i, line in enumerate(lines):
        match = REF_HEADING.match(line.strip("\r\n"))
        if match:
            level = len(match.group(1)) if match.group(1) else 0
            candidates.append((i, level, line.strip()))
    if not candidates:
        return None
    start_line, level, heading = candidates[-1]
    end_line = len(lines)
    if level:
        for j in range(start_line + 1, len(lines)):
            heading_match = re.match(r"^(#{1,6})\s+", lines[j])
            if heading_match and len(heading_match.group(1)) <= level:
                end_line = j
                break
    else:
        for j in range(start_line + 1, len(lines)):
            if APPENDIX_HEADING.match(lines[j].strip()):
                end_line = j
                break
    return {"start": offsets[start_line], "content_start": offsets[start_line] + len(lines[start_line]),
            "end": offsets[end_line] if end_line < len(lines) else len(text),
            "heading": heading, "level": level, "start_line": start_line, "end_line": end_line}


def parse_reference_entries(section_text: str) -> list[dict[str, Any]]:
    if not section_text.strip():
        return []
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    start_pattern = re.compile(r"^\s*(?:\[([^\]\d][^\]]*)\]|\[(\d+)\]|(\d+)[.)])\s*(.*)$")
    lines = section_text.splitlines()
    if not any(start_pattern.match(line) for line in lines):
        # Author-date bibliographies are commonly unnumbered, one blank-separated paragraph per work.
        paragraphs = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"(?:\r?\n\s*){2,}", section_text.strip())]
        return [{"label": str(i), "raw": p, "inferred_label": True}
                for i, p in enumerate(paragraphs, 1) if p]
    for line in lines:
        match = start_pattern.match(line)
        if match:
            if current:
                current["raw"] = current["raw"].strip()
                entries.append(current)
            label = match.group(1) or match.group(2) or match.group(3)
            current = {"label": label, "raw": match.group(4).strip()}
        elif line.strip():
            if current is None:
                current = {"label": str(len(entries) + 1), "raw": line.strip(), "inferred_label": True}
            else:
                current["raw"] += " " + line.strip()
    if current:
        current["raw"] = current["raw"].strip()
        entries.append(current)
    return [e for e in entries if e["raw"]]


def in_reference(position: int, section: dict[str, Any] | None) -> bool:
    return bool(section and section["start"] <= position < section["end"])


def raw_citations(text: str) -> list[dict[str, Any]]:
    section = locate_reference_section(text)
    patterns = [
        ("pandoc", re.compile(r"\[[^\]\n]*@[A-Za-z0-9_:.#$%&+?<>~/=-][^\]\n]*\]")),
        ("superscript", re.compile(r"<sup>\s*\[?\d+(?:\s*[-–—,;]\s*\d+)*\]?\s*</sup>", re.I)),
        ("numeric", re.compile(r"(?<!\[)\[\d+(?:\s*[-–—,;]\s*\d+)*\](?!\()")),
    ]
    matches = []
    for kind, pattern in patterns:
        for match in pattern.finditer(text):
            if in_reference(match.start(), section):
                continue
            if any(match.start() < x["end"] and match.end() > x["start"] for x in matches):
                continue
            matches.append({"kind": kind, "start": match.start(), "end": match.end(),
                            "marker": match.group(0)})
    matches.sort(key=lambda x: x["start"])
    result = []
    for i, match in enumerate(matches, 1):
        before = text[max(0, match["start"] - 220):match["start"]]
        after = text[match["end"]:match["end"] + 80]
        result.append({"citation_id": f"C{i:04d}", "kind": match["kind"],
                       "marker": match["marker"], "context": before + "⟦CITATION⟧" + after})
    return result


def probable_author_date_citations(text: str) -> list[str]:
    section = locate_reference_section(text)
    body = text[:section["start"]] + text[section["end"]:] if section else text
    patterns = [r"\([^()\n]{1,160},\s*(?:18|19|20|21)\d{2}[a-z]?(?:;[^()]*)?\)",
                r"\b[A-Z][A-Za-z'’-]+(?:\s+et al\.)?\s+\((?:18|19|20|21)\d{2}[a-z]?\)"]
    return [m.group(0) for pattern in patterns for m in re.finditer(pattern, body)][:30]


def role_path_strings(value: Any, role: str) -> list[str]:
    found = []
    if isinstance(value, dict):
        for key, item in value.items():
            if role in str(key).casefold():
                if isinstance(item, str):
                    found.append(item)
                elif isinstance(item, list):
                    found.extend(x for x in item if isinstance(x, str))
            found.extend(role_path_strings(item, role))
    elif isinstance(value, list):
        for item in value:
            found.extend(role_path_strings(item, role))
    return found


def resolve_input(value: str, input_dir: Path) -> Path:
    p = Path(value)
    if p.is_absolute():
        return p
    direct = input_dir / p
    if direct.exists():
        return direct
    matches = [x for x in input_dir.rglob(p.name) if x.is_file()]
    if len(matches) == 1:
        return matches[0]
    return direct


def discover(case: dict[str, Any], input_dir: Path, case_path: Path,
             manuscript_arg: str = "", library_args: list[str] | None = None) -> tuple[list[Path], list[Path], Path | None, list[str]]:
    warnings = []
    files = [p for p in input_dir.rglob("*") if p.is_file() and not p.is_symlink()]
    files = [p for p in files if p.resolve() != case_path.resolve() and p.name != "task.md"]
    libraries = []
    for p in files:
        if p.suffix.casefold() == ".json":
            try:
                parsed = parse_json_library(read_text(p), str(p))
                if parsed and any(r.get("authors") or r.get("year") or valid_doi(r.get("doi"))
                                  or r.get("container_title") for r in parsed):
                    libraries.append(p)
            except (OSError, ValueError, json.JSONDecodeError):
                pass
        elif looks_like_library(p):
            libraries.append(p)
    declared_libraries = (role_path_strings(case, "library") +
                          role_path_strings(case, "bibliography_file") +
                          role_path_strings(case, "reference_file"))
    if declared_libraries:
        declared_matches = [p for p in files if any(p.name == Path(x).name or str(p).endswith(x)
                                                  for x in declared_libraries)]
        libraries = declared_matches
        if not declared_matches:
            warnings.append("Declared library path(s) were not found; unrelated JSON/files were not substituted")
    if library_args:
        libraries = [resolve_input(x, input_dir) for x in library_args]
    candidates = [p for p in files if p.suffix.casefold() in {".md", ".markdown", ".txt", ".docx"}
                  and p not in libraries]
    manuscript = resolve_input(manuscript_arg, input_dir) if manuscript_arg else None
    if manuscript is None and candidates:
        role_names = role_path_strings(case, "manuscript") + role_path_strings(case, "draft")
        role_matches = [p for p in candidates if any(p.name == Path(x).name or str(p).endswith(x) for x in role_names)]
        named = [p for p in candidates if re.search(r"manuscript|draft|稿件|正文", p.name, re.I)]
        if len(role_matches) == 1:
            manuscript = role_matches[0]
        elif len(candidates) == 1:
            manuscript = candidates[0]
        elif len(named) == 1:
            manuscript = named[0]
            warnings.append(f"Selected manuscript by filename: {manuscript.name}; confirm against task.md")
        else:
            warnings.append("Ambiguous manuscript; rerun inspect with --manuscript")
    if not libraries:
        warnings.append("No supported external library detected; existing bibliography can be preserved as legacy entries")
    return files, libraries, manuscript, warnings


def command_inspect(args: argparse.Namespace) -> int:
    input_dir, work, output = Path(args.input_dir), Path(args.work), Path(args.output)
    case_path = Path(args.case)
    case = load_json(case_path, {})
    if not isinstance(case, dict):
        raise ValueError("case.json must contain an object")
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    # A truthful partial result exists before potentially expensive parsing begins.
    initialise_result(case, output, ["Inspection in progress; no processed result is yet implied"])
    files, library_paths, manuscript_path, warnings = discover(case, input_dir, case_path,
                                                               args.manuscript, args.library)
    records, parse_errors = [], []
    for path in library_paths:
        try:
            parsed = parse_library(path)
            if not parsed:
                parse_errors.append(f"No reference records parsed from {path}")
            records.extend(parsed)
        except (OSError, ValueError, ET.ParseError, json.JSONDecodeError) as exc:
            parse_errors.append(f"{path}: {exc}")
    for i, record in enumerate(records, 1):
        record["record_id"] = f"R{i:04d}"
    warnings.extend(parse_errors)
    dedup = duplicate_decisions(records)
    manuscript_info: dict[str, Any] = {"path": str(manuscript_path) if manuscript_path else None}
    if manuscript_path:
        try:
            text, fmt = read_manuscript(manuscript_path)
            (work / "manuscript_source.txt").write_text(text, encoding="utf-8")
            heading_count = sum(bool(REF_HEADING.match(line.strip("\r\n"))) for line in text.splitlines())
            if heading_count > 1:
                warnings.append("Multiple reference-section headings detected; consolidate explicitly before automatic rebuilding")
            section = locate_reference_section(text)
            entries = parse_reference_entries(text[section["content_start"]:section["end"]]) if section else []
            manuscript_info.update({"format": fmt, "characters": len(text),
                                    "reference_section": section, "reference_entries": entries,
                                    "citations": raw_citations(text),
                                    "sha256": __import__("hashlib").sha256(manuscript_path.read_bytes()).hexdigest()})
        except (OSError, ValueError) as exc:
            warnings.append(str(exc))
    else:
        warnings.append("No manuscript selected")
    inventory = {"case_id": case_identifier(case), "input_dir": str(input_dir),
                 "manuscript": manuscript_info, "libraries": [str(x) for x in library_paths],
                 "input_files": [{"path": str(p), "bytes": p.stat().st_size} for p in files],
                 "record_count": len(records), "warnings": warnings}
    dump(work / "inventory.json", inventory)
    dump(work / "records.json", {"records": records})
    dump(work / "dedup.json", dedup)
    lines = ["# Reference records (parsed from supplied files)", "",
             "Only supplied metadata are shown; empty fields are not inferred.", "",
             "| ID | Key | Year | First author | Title | DOI | Source |", "|---|---|---|---|---|---|---|"]
    for r in records:
        vals = [r["record_id"], r.get("citation_key", ""), r.get("year", ""),
                (r.get("authors") or [""])[0], r.get("title", ""), r.get("doi", ""),
                f"{Path(r['source_file']).name}#{r['source_index']}"]
        lines.append("| " + " | ".join(str(v).replace("|", "\\|")[:240] for v in vals) + " |")
    (work / "records.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    queue = {"automatic_merges": dedup["automatic_groups"], "merge_review": dedup["review_pairs"],
             "existing_citations": manuscript_info.get("citations", []),
             "instruction": "Review claim-level support from actual source text; metadata agreement alone is not semantic support."}
    dump(work / "review_queue.json", queue)
    initialise_result(case, output, warnings + ["Reference processing has not yet been applied"])
    print(json.dumps({"status": "inspected", "case_id": case_identifier(case),
                      "records": len(records), "manuscript": manuscript_info.get("path"),
                      "citations": len(manuscript_info.get("citations", [])),
                      "reference_entries": len(manuscript_info.get("reference_entries", [])),
                      "automatic_merge_groups": len(dedup["automatic_groups"]),
                      "merge_review_pairs": len(dedup["review_pairs"]), "warnings": warnings},
                     ensure_ascii=False, indent=2))
    return 0


def replace_exact(text: str, target: str, replacement: str, occurrence: int = 1) -> tuple[str, tuple[int, int]]:
    if not target:
        raise ValueError("Empty edit target is not allowed")
    starts = [m.start() for m in re.finditer(re.escape(target), text)]
    if not starts:
        raise ValueError("Edit target not found: " + target[:160])
    if occurrence < 1 or occurrence > len(starts):
        raise ValueError(f"Edit occurrence {occurrence} outside 1..{len(starts)}")
    if len(starts) > 1 and occurrence == 1:
        raise ValueError(f"Ambiguous edit target occurs {len(starts)} times; set occurrence or use more context")
    start = starts[occurrence - 1]
    return text[:start] + replacement + text[start + len(target):], (start, start + len(target))


def add_legacy_work(works: list[dict[str, Any]], entry: dict[str, Any], source: str) -> dict[str, Any]:
    work = {k: [] if k == "authors" else "" for k in FIELDS}
    work.update({"work_id": f"L{sum(bool(w.get('legacy')) for w in works) + 1:03d}",
                 "title": "", "formatted": entry["raw"], "legacy": True,
                 "source_record_ids": [], "citation_keys": [], "source_files": [source],
                 "metadata_conflicts": {}})
    works.append(work)
    return work


def register_alias(aliases: dict[str, str], key: str, work_id: str) -> None:
    normalized = key.strip().casefold()
    if not normalized:
        return
    if normalized in aliases and aliases[normalized] != work_id:
        raise ValueError(f"Ambiguous citation key/identifier {key!r}: use record_id and repair the input conflict")
    aliases[normalized] = work_id


def map_reference_entries(entries: list[dict[str, Any]], works: list[dict[str, Any]],
                          records: list[dict[str, Any]], decisions: dict[str, Any],
                          source: str) -> tuple[dict[str, str], list[str]]:
    aliases: dict[str, str] = {}
    for work in works:
        register_alias(aliases, work["work_id"], work["work_id"])
        for key in work.get("citation_keys", []):
            register_alias(aliases, key, work["work_id"])
        if valid_doi(work.get("doi")):
            register_alias(aliases, work["doi"], work["work_id"])
    for rec in records:
        work_id = next(w["work_id"] for w in works if rec["record_id"] in w["source_record_ids"])
        register_alias(aliases, rec["record_id"], work_id)
        if rec.get("citation_key"):
            register_alias(aliases, rec["citation_key"], work_id)
    reference_map = decisions.get("reference_map", {})
    label_map, warnings = {}, []
    for entry in entries:
        label, raw = entry["label"], entry["raw"]
        mapped = reference_map.get(label)
        work_id = ""
        if mapped:
            work_id = aliases.get(str(mapped).casefold(), str(mapped))
            if work_id not in {w["work_id"] for w in works}:
                raise ValueError(f"reference_map[{label!r}] does not resolve to a work: {mapped}")
        if not work_id and label.casefold() in aliases:
            work_id = aliases[label.casefold()]
        doi_match = re.search(r"(?:doi\s*:\s*|doi\.org/)(10\.\d{4,9}/\S+)", raw, re.I)
        if not work_id and doi_match:
            work_id = aliases.get(normalize_doi(doi_match.group(1)), "")
            if not work_id:
                warnings.append(f"Bibliography entry [{label}] has an unmatched DOI; title fallback is blocked")
        if not work_id and not doi_match:
            normalized_entry = norm_title(raw)
            years = set(re.findall(r"(?:18|19|20|21)\d{2}", raw))
            matches = []
            for work in works:
                title = norm_title(work.get("title"))
                author = first_author(work)
                if (len(title) >= 8 and title in normalized_entry and author and author in normalized_entry
                        and work.get("year") and work["year"] in years):
                    matches.append(work)
            if len(matches) == 1:
                work_id = matches[0]["work_id"]
            elif len(matches) > 1:
                warnings.append(f"Bibliography entry [{label}] matches multiple records; retained as legacy")
        if not work_id:
            work_id = add_legacy_work(works, entry, source)["work_id"]
            warnings.append(f"Bibliography entry [{label}] not matched to library; preserved as {work_id}")
        if label in label_map and label_map[label] != work_id:
            raise ValueError(f"Duplicate bibliography label [{label}] maps to different works")
        label_map[label] = work_id
    return label_map, warnings


def expand_numeric(content: str) -> list[str]:
    labels = []
    for part in re.split(r"[,;]", content):
        part = part.strip().strip("[]")
        match = re.fullmatch(r"(\d+)\s*[-–—]\s*(\d+)", part)
        if match:
            a, b = map(int, match.groups())
            if b < a or b - a > 500:
                raise ValueError(f"Invalid citation range: {part}")
            labels.extend(str(x) for x in range(a, b + 1))
        elif part.isdigit():
            labels.append(part)
        else:
            raise ValueError(f"Unsupported numeric citation component: {part}")
    return labels


def token_text(index: int) -> str:
    return f"\ue000{index}\ue001"


def format_numeric_numbers(numbers: list[int]) -> str:
    values = sorted(set(numbers))
    runs, current = [], []
    for value in values:
        if current and value != current[-1] + 1:
            runs.append(current)
            current = []
        current.append(value)
    if current:
        runs.append(current)
    parts = [str(run[0]) if len(run) == 1 else f"{run[0]},{run[-1]}" if len(run) == 2
             else f"{run[0]}-{run[-1]}" for run in runs]
    return ",".join(parts)


def short_author(work: dict[str, Any]) -> str:
    authors = work.get("authors") or []
    if not authors:
        return work.get("title", "Unknown")[:40]
    first = authors[0]
    family = first.split(",", 1)[0] if "," in first else first.split()[-1]
    if len(authors) == 1:
        return family
    if len(authors) == 2:
        second = authors[1]
        return family + " & " + (second.split(",", 1)[0] if "," in second else second.split()[-1])
    return family + " et al."


def format_marker(items: list[dict[str, Any]], style: str, number_map: dict[str, int],
                  works: dict[str, dict[str, Any]]) -> str:
    # Repeated works in one marker are collapsed while their first locator is retained.
    unique = []
    seen = set()
    for item in items:
        if item["work_id"] not in seen:
            unique.append(item)
            seen.add(item["work_id"])
    items = unique
    if style == "author-date":
        chunks = []
        for item in items:
            work = works[item["work_id"]]
            chunk = f"{short_author(work)}, {work.get('year') or 'n.d.'}"
            if item.get("locator"):
                chunk += ", " + item["locator"]
            chunks.append(chunk)
        return "(" + "; ".join(chunks) + ")"
    # Locators stay attached to their work; range compaction is used only without locators.
    if any(item.get("locator") for item in items):
        content = ",".join(str(number_map[item["work_id"]]) +
                           (", " + item["locator"] if item.get("locator") else "") for item in items)
    else:
        content = format_numeric_numbers([number_map[item["work_id"]] for item in items])
    return f"<sup>[{content}]</sup>" if style == "numeric-superscript" else f"[{content}]"


def evidence_check(evidence: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(evidence, dict):
        return {"status": "missing", "quote_check": "not_checked"}
    out = copy.deepcopy(evidence)
    quote, source = evidence.get("quote", ""), evidence.get("source", "")
    if not quote:
        out["quote_check"] = "not_checked"
        return out
    if not isinstance(quote, str) or not isinstance(source, str):
        raise ValueError("Evidence quote and source must be strings")
    normalized_quote = re.sub(r"\s+", " ", quote).strip()
    selected_ids = set(evidence.get("record_ids") or [])
    selected = [r for r in records if r["record_id"] in selected_ids]

    def record_haystacks() -> list[str]:
        values = []
        for rec in selected:
            if rec.get("abstract"):
                values.append(rec["abstract"])
            if rec.get("raw_fields"):
                values.append(json.dumps(rec["raw_fields"], ensure_ascii=False))
        return values

    haystacks: list[str] = []
    path = Path(source) if source else None
    source_is_library = False
    if path is not None:
        for rec in records:
            rec_path = Path(rec.get("source_file", ""))
            try:
                if path.exists() and rec_path.exists():
                    same = path.resolve() == rec_path.resolve()
                else:
                    same = str(path) == str(rec_path) or path.name == rec_path.name
            except OSError:
                same = False
            if same:
                source_is_library = True
                break
    if path is not None and source and not path.exists() and not source_is_library:
        out["quote_check"] = "source_missing"
        return out
    if path is not None and path.exists() and path.suffix.casefold() in {
            ".txt", ".md", ".json", ".bib", ".ris", ".xml"}:
        if source_is_library:
            # Do not let record B's quotation substantiate a citation to record A.
            haystacks.extend(record_haystacks())
        else:
            try:
                haystacks.append(read_text(path))
            except (OSError, ValueError):
                pass
    elif not source or source_is_library:
        haystacks.extend(record_haystacks())
    if not haystacks:
        out["quote_check"] = "source_not_machine_readable"
    elif any(normalized_quote in re.sub(r"\s+", " ", h) for h in haystacks):
        out["quote_check"] = "exact_normalized_match"
    else:
        out["quote_check"] = "quote_not_found"
    return out


def substantive_evidence(evidence: Any) -> bool:
    return bool(isinstance(evidence, dict) and
                isinstance(evidence.get("quote"), str) and evidence["quote"].strip() and
                isinstance(evidence.get("source"), str) and evidence["source"].strip() and
                isinstance(evidence.get("locator"), str) and evidence["locator"].strip() and
                evidence.get("status") != "missing" and
                evidence.get("quote_check") in {"exact_normalized_match", "source_not_machine_readable"})


def make_new_paragraph(text: str, template: ET.Element | None, ns: str) -> ET.Element:
    p = ET.Element(ns + "p")
    if template is not None:
        ppr = template.find(ns + "pPr")
        if ppr is not None:
            p.append(copy.deepcopy(ppr))
    r, t = ET.SubElement(p, ns + "r"), ET.SubElement(p, ns + "t")
    t.text = text
    if text.startswith(" ") or text.endswith(" "):
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    return p


def replace_docx_span(paragraph: ET.Element, start: int, end: int, replacement: str, ns: str) -> None:
    nodes = list(paragraph.iter(ns + "t"))
    texts = [node.text or "" for node in nodes]
    offsets, pos = [], 0
    for value in texts:
        offsets.append(pos)
        pos += len(value)
    if start < 0 or end > pos or start > end:
        raise ValueError("DOCX text span outside paragraph")
    if not nodes:
        r = ET.SubElement(paragraph, ns + "r")
        t = ET.SubElement(r, ns + "t")
        t.text = replacement
        return
    start_idx = next((i for i, off in enumerate(offsets) if off + len(texts[i]) > start),
                     len(nodes) - 1)
    end_pos = max(start, end - 1)
    end_idx = next((i for i, off in enumerate(offsets) if off + len(texts[i]) > end_pos),
                   len(nodes) - 1)
    start_local = max(0, start - offsets[start_idx])
    end_local = max(0, end - offsets[end_idx])
    prefix = texts[start_idx][:start_local]
    suffix = texts[end_idx][end_local:]
    nodes[start_idx].text = prefix + replacement + (suffix if start_idx == end_idx else "")
    if start_idx != end_idx:
        for i in range(start_idx + 1, end_idx):
            nodes[i].text = ""
        nodes[end_idx].text = suffix
    for node in nodes:
        if node.text and (node.text.startswith(" ") or node.text.endswith(" ")):
            node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def update_docx_paragraph(paragraph: ET.Element, new_text: str, ns: str) -> None:
    old_text = "".join(t.text or "" for t in paragraph.iter(ns + "t"))
    if old_text == new_text:
        return
    matcher = difflib.SequenceMatcher(None, old_text, new_text, autojunk=False)
    for tag, i1, i2, j1, j2 in reversed(matcher.get_opcodes()):
        if tag != "equal":
            replace_docx_span(paragraph, i1, i2, new_text[j1:j2], ns)


def apply_docx_superscript(root: ET.Element, ns: str) -> None:
    """Convert temporary <sup> markers to actual Word run properties."""
    for run in list(root.iter(ns + "r")):
        nodes = list(run.iter(ns + "t"))
        combined = "".join(t.text or "" for t in nodes)
        if "<sup>" not in combined:
            continue
        if len(nodes) != 1 or any(child.tag not in {ns + "rPr", ns + "t"} for child in list(run)):
            raise ValueError("Superscript marker crosses a complex DOCX run; use numeric-bracket or repair manually")
        pieces = re.split(r"<sup>(.*?)</sup>", combined)
        if len(pieces) < 3:
            raise ValueError("Unclosed temporary superscript marker in DOCX")
        parent = next(x for x in root.iter() if run in list(x))
        position = list(parent).index(run)
        rpr = run.find(ns + "rPr")
        new_runs = []
        for index, piece in enumerate(pieces):
            if not piece:
                continue
            new_run = ET.Element(ns + "r")
            if rpr is not None:
                new_run.append(copy.deepcopy(rpr))
            if index % 2:
                props = new_run.find(ns + "rPr")
                if props is None:
                    props = ET.Element(ns + "rPr")
                    new_run.insert(0, props)
                for old in list(props.findall(ns + "vertAlign")):
                    props.remove(old)
                ET.SubElement(props, ns + "vertAlign", {ns + "val": "superscript"})
            node = ET.SubElement(new_run, ns + "t")
            node.text = piece
            new_runs.append(new_run)
        parent.remove(run)
        for offset, new_run in enumerate(new_runs):
            parent.insert(position + offset, new_run)


def register_docx_namespaces(xml: bytes) -> dict[str, str]:
    """Retain source prefixes referenced by values such as mc:Ignorable."""
    namespaces: dict[str, str] = {}
    for _, (prefix, uri) in ET.iterparse(io.BytesIO(xml), events=("start-ns",)):
        namespaces[prefix] = uri
        if not prefix or prefix == "xml" or re.fullmatch(r"ns\d+", prefix):
            continue
        try:
            ET.register_namespace(prefix, uri)
        except ValueError:
            continue
    return namespaces


def write_updated_docx(source: Path, new_text: str, destination: Path, superscript: bool = False) -> None:
    root, paragraphs, old_texts, source_xml = docx_paragraphs(source)
    source_namespaces = register_docx_namespaces(source_xml)
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    new_texts = new_text.split("\n\n")
    matcher = difflib.SequenceMatcher(None, old_texts, new_texts, autojunk=False)
    for tag, i1, i2, j1, j2 in reversed(matcher.get_opcodes()):
        if tag == "equal":
            continue
        if tag in {"replace", "delete"}:
            pair_count = min(i2 - i1, j2 - j1)
            for offset in range(pair_count):
                update_docx_paragraph(paragraphs[i1 + offset], new_texts[j1 + offset], ns)
            for index in range(i1 + pair_count, i2):
                p = paragraphs[index]
                parent = next((x for x in root.iter() if p in list(x)), None)
                if parent is not None and parent.tag == ns + "body":
                    parent.remove(p)
                else:
                    update_docx_paragraph(p, "", ns)
            if j2 - j1 > pair_count and pair_count > 0:
                # Insert after the last paired paragraph, including replacements at paragraph zero.
                anchor = paragraphs[i1 + pair_count - 1]
                parent = next(x for x in root.iter() if anchor in list(x))
                insert_at = list(parent).index(anchor) + 1
                for text in new_texts[j1 + pair_count:j2]:
                    parent.insert(insert_at, make_new_paragraph(text, anchor, ns))
                    insert_at += 1
        elif tag == "insert":
            if i1 > 0:
                anchor = paragraphs[i1 - 1]
                parent = next(x for x in root.iter() if anchor in list(x))
                insert_at = list(parent).index(anchor) + 1
                for text in new_texts[j1:j2]:
                    parent.insert(insert_at, make_new_paragraph(text, anchor, ns))
                    insert_at += 1
            elif paragraphs:
                anchor = paragraphs[0]
                parent = next(x for x in root.iter() if anchor in list(x))
                for text in reversed(new_texts[j1:j2]):
                    parent.insert(list(parent).index(anchor), make_new_paragraph(text, anchor, ns))
    if superscript:
        apply_docx_superscript(root, ns)
    ET.register_namespace("w", "http://schemas.openxmlformats.org/wordprocessingml/2006/main")
    # ElementTree does not know that a prefix inside mc:Ignorable's string value
    # needs a declaration when no QName otherwise uses that namespace.
    required_prefixes = set()
    used_uris = set()
    for element in root.iter():
        if isinstance(element.tag, str) and element.tag.startswith("{"):
            used_uris.add(element.tag[1:].split("}", 1)[0])
        for name, value in element.attrib.items():
            if name.startswith("{"):
                used_uris.add(name[1:].split("}", 1)[0])
            if name == "{http://schemas.openxmlformats.org/markup-compatibility/2006}Ignorable":
                required_prefixes.update(value.split())
    for prefix in required_prefixes:
        uri = source_namespaces.get(prefix)
        if uri and uri not in used_uris:
            root.set(f"xmlns:{prefix}", uri)
    xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as zin, zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, xml if item.filename == "word/document.xml" else zin.read(item.filename))


def render_docx(docx_path: Path, output: Path) -> tuple[list[str], list[str]]:
    artifacts, warnings = [], []
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if not office:
        return artifacts, ["DOCX written, but no LibreOffice renderer was available for PDF/PNG preview"]
    try:
        subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", str(output),
                        str(docx_path)], check=True, capture_output=True, timeout=90)
        pdf = output / (docx_path.stem + ".pdf")
        if pdf.exists():
            artifacts.append(pdf.name)
            pdftoppm = shutil.which("pdftoppm")
            if pdftoppm:
                subprocess.run([pdftoppm, "-f", "1", "-singlefile", "-r", "120", "-png",
                                str(pdf), str(output / "manuscript_preview")],
                               check=True, capture_output=True, timeout=60)
                if (output / "manuscript_preview.png").exists():
                    artifacts.append("manuscript_preview.png")
            else:
                warnings.append("PDF rendered; pdftoppm unavailable for PNG preview")
        else:
            warnings.append("LibreOffice returned without producing the expected PDF")
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
        warnings.append(f"DOCX preview rendering failed: {exc}")
    return artifacts, warnings


def command_apply(args: argparse.Namespace) -> int:
    work, output = Path(args.work), Path(args.output)
    inventory = load_json(work / "inventory.json")
    if not inventory:
        raise ValueError("Run inspect first: inventory.json is missing")
    case_path = Path(args.case)
    case = load_json(case_path, {})
    decisions = load_json(args.decisions)
    if decisions is None:
        raise ValueError(f"Decision file was not found: {args.decisions}")
    if not isinstance(decisions, dict):
        raise ValueError("Decision file must contain a JSON object, not an array or scalar")
    records_payload = load_json(work / "records.json", {})
    if not isinstance(records_payload, dict) or not isinstance(records_payload.get("records", []), list):
        raise ValueError("records.json must contain an object with a records array; rerun inspect")
    records = records_payload.get("records", [])
    manuscript_path = Path(args.manuscript) if args.manuscript else Path(inventory["manuscript"].get("path") or "")
    if not manuscript_path.exists():
        raise ValueError("Valid manuscript is required; pass --manuscript or rerun inspect")
    text, fmt = read_manuscript(manuscript_path)
    if sum(bool(REF_HEADING.match(line.strip("\r\n"))) for line in text.splitlines()) > 1:
        raise ValueError("Multiple reference sections are not auto-merged; consolidate them explicitly with a verified map")
    works, merge_changes = build_works(records, decisions)
    changes = list(merge_changes)
    warnings, errors = [], []
    section = locate_reference_section(text)
    entries = parse_reference_entries(text[section["content_start"]:section["end"]]) if section else []
    label_map, map_warnings = map_reference_entries(entries, works, records, decisions, str(manuscript_path))
    warnings.extend(map_warnings)
    works_by_id = {w["work_id"]: w for w in works}
    aliases: dict[str, str] = {}
    for work in works:
        register_alias(aliases, work["work_id"], work["work_id"])
        if valid_doi(work.get("doi")):
            register_alias(aliases, work["doi"], work["work_id"])
        for key in work.get("citation_keys", []):
            register_alias(aliases, key, work["work_id"])
        for rid in work.get("source_record_ids", []):
            register_alias(aliases, rid, work["work_id"])

    def resolve(value: str, original_label: bool = False) -> str:
        key = value.strip().lstrip("@").casefold()
        if original_label and key in label_map:
            return label_map[key]
        if key in aliases:
            return aliases[key]
        if valid_doi(key) and normalize_doi(key) in aliases:
            return aliases[normalize_doi(key)]
        raise ValueError(f"Citation does not resolve to a supplied record: {value}")

    tokens: list[dict[str, Any]] = []

    def register_token(items: list[dict[str, Any]], origin: str, raw: str = "",
                       evidence: dict[str, Any] | None = None, claim: str = "") -> str:
        index = len(tokens)
        tokens.append({"items": items, "origin": origin, "raw": raw,
                       "evidence": evidence or {}, "claim": claim})
        return token_text(index)

    format_overrides: dict[str, str] = {}
    for alias, specification in decisions.get("format_overrides", {}).items():
        if isinstance(specification, str):
            override_text, override_reason = specification, ""
        else:
            override_text = specification.get("text", "")
            override_reason = specification.get("reason", "")
        if not override_text or not override_reason:
            raise ValueError("Each format override requires text and a reason; use supplied metadata only")
        format_overrides[resolve(str(alias))] = override_text
        changes.append({"type": "format_override", "target": alias, "text": override_text,
                        "reason": override_reason})

    # Exact, auditable text edits precede citation parsing. Bibliography content is rebuilt separately.
    for index, edit in enumerate(decisions.get("text_edits", []), 1):
        section = locate_reference_section(text)
        old, new = edit.get("old", ""), edit.get("new", "")
        text, span = replace_exact(text, old, new, int(edit.get("occurrence", 1)))
        if section and span[0] < section["end"] and span[1] > section["start"]:
            raise ValueError("text_edits must not directly alter the reference section; use record decisions")
        if not edit.get("reason"):
            raise ValueError("Every text edit requires a reason")
        changes.append({"type": "text_edit", "edit_id": f"E{index:03d}", "old": old,
                        "new": new, "reason": edit["reason"]})
    for index, removal in enumerate(decisions.get("removals", []), 1):
        section = locate_reference_section(text)
        target = removal.get("target", "")
        text, span = replace_exact(text, target, "", int(removal.get("occurrence", 1)))
        if section and span[0] < section["end"] and span[1] > section["start"]:
            raise ValueError("removals must not directly alter the reference section; use citation/include decisions")
        changes.append({"type": "removal", "target": target,
                        "reason": removal.get("reason", "requested removal")})
    for index, insertion in enumerate(decisions.get("insertions", []), 1):
        anchor = insertion.get("anchor", "")
        values = insertion.get("records") or insertion.get("record_ids") or []
        if not values:
            raise ValueError(f"Insertion {index} has no records")
        items = [{"work_id": resolve(str(value)), "locator": insertion.get("locator", "")}
                 for value in values]
        evidence = insertion.get("evidence", {})
        if isinstance(evidence, dict):
            evidence = dict(evidence, record_ids=values)
        checked = evidence_check(evidence, records)
        if checked.get("quote_check") == "quote_not_found":
            raise ValueError(f"Insertion {index} evidence quote not found in declared source")
        token = register_token(items, "insertion", evidence=checked,
                               claim=insertion.get("claim", anchor))
        # Locate the selected anchor without changing it, then place one marker deterministically.
        section = locate_reference_section(text)
        text, (anchor_start, anchor_end) = replace_exact(
            text, anchor, anchor, int(insertion.get("occurrence", 1)))
        if in_reference(anchor_start, section):
            raise ValueError("Citation insertions must target body/caption/appendix text, not bibliography entries")
        position = insertion.get("position", "before_terminal_punctuation")
        if position == "after":
            position = "after_anchor"
        if position not in {"before_terminal_punctuation", "before_anchor", "after_anchor"}:
            raise ValueError(f"Unsupported citation position: {position}")
        citation_style = decisions.get("style", {}).get("citation", "numeric-bracket")
        if position == "before_anchor":
            insert_at = anchor_start
            prefix, suffix = "", "" if citation_style == "numeric-superscript" else " "
        else:
            insert_at = anchor_end
            if position == "before_terminal_punctuation":
                trailing = re.search(r"([.!?。！？；;]+)(\s*)$", anchor)
                if trailing:
                    insert_at = anchor_start + trailing.start(1)
            preceding = text[:insert_at]
            prefix = "" if citation_style == "numeric-superscript" or not preceding or preceding[-1].isspace() else " "
            suffix = ""
        text = text[:insert_at] + prefix + token + suffix + text[insert_at:]
        changes.append({"type": "citation_insertion", "anchor": anchor, "records": values,
                        "evidence": checked, "reason": insertion.get("rationale", "claim-level source binding")})

    section = locate_reference_section(text)
    combined = re.compile(r"\{\{cite:([^}]+)\}\}|\[[^\]\n]*@[A-Za-z0-9_:.#$%&+?<>~/=-][^\]\n]*\]|<sup>\s*\[?\d+(?:\s*[-–—,;]\s*\d+)*\]?\s*</sup>|(?<!\[)\[\d+(?:\s*[-–—,;]\s*\d+)*\](?!\()", re.I)

    def replace_citation(match: re.Match[str]) -> str:
        raw = match.group(0)
        if in_reference(match.start(), section):
            return raw
        try:
            items = []
            if raw.startswith("{{cite:"):
                content = match.group(1)
                for value in re.split(r"[;,]", content):
                    if value.strip():
                        items.append({"work_id": resolve(value), "locator": ""})
            elif "@" in raw:
                for part in raw[1:-1].split(";"):
                    key_match = re.search(r"@([A-Za-z0-9_:.#$%&+?<>~/=-]+)", part)
                    if not key_match:
                        continue
                    trailing = part[key_match.end():].strip(" ,")
                    items.append({"work_id": resolve(key_match.group(1), original_label=True), "locator": trailing})
            else:
                content = re.sub(r"<sup>|\]|</sup>|\[", "", raw, flags=re.I)
                items = [{"work_id": resolve(label, original_label=True), "locator": ""}
                         for label in expand_numeric(content)]
            if not items:
                raise ValueError("empty citation")
            return register_token(items, "existing", raw=raw)
        except ValueError as exc:
            errors.append(f"Unresolved citation {raw[:120]}: {exc}")
            return raw

    text = combined.sub(replace_citation, text)
    order: list[str] = []
    for match in TOKEN_RE.finditer(text):
        token = tokens[int(match.group(1))]
        for item in token["items"]:
            if item["work_id"] not in order:
                order.append(item["work_id"])
    bib_options = decisions.get("bibliography", {})
    unsupported_author_date = probable_author_date_citations(text)
    include_all = bib_options.get("include", "cited") == "all"
    preserve_entries_only = False
    if unsupported_author_date:
        errors.append("Potential author-date citations remain; convert them with explicit record-bound text_edits before rebuilding")
        include_all, preserve_entries_only = True, True  # fail closed: preserve original entries
    if entries and not tokens and not include_all and not bib_options.get("allow_empty"):
        errors.append("No supported citations were parsed for a nonempty bibliography; bibliography preserved instead of deletion")
        include_all, preserve_entries_only = True, True
    if errors and entries:
        # Mixed resolved/unresolved citations must not drop the unresolved work's original entry.
        include_all, preserve_entries_only = True, True
    if include_all:
        included_ids = list(dict.fromkeys(label_map.values())) if preserve_entries_only else [w["work_id"] for w in works]
        for work_id in included_ids:
            if work_id not in order:
                order.append(work_id)
    style = decisions.get("style", {}).get("citation", "numeric-bracket")
    if style not in {"numeric-bracket", "numeric-superscript", "author-date"}:
        raise ValueError("style.citation must be numeric-bracket, numeric-superscript, or author-date")
    bib_style = decisions.get("style", {}).get("bibliography", "gbt7714")
    if bib_style not in {"gbt7714", "apa7", "custom"}:
        raise ValueError("style.bibliography must be gbt7714, apa7, or custom with format_overrides")
    if style == "author-date":
        ordered = sorted(order, key=lambda wid: (short_author(works_by_id[wid]).casefold(),
                         works_by_id[wid].get("year", ""), works_by_id[wid].get("title", "")))
    else:
        ordered = order
    number_map = {wid: i + 1 for i, wid in enumerate(ordered)}
    old_new_map = {label: number_map[wid] for label, wid in label_map.items() if wid in number_map}
    citation_records = []
    # Rebuild in one forward pass so positions are final-document offsets even when marker lengths differ.
    pieces, cursor, output_position = [], 0, 0
    for match in TOKEN_RE.finditer(text):
        plain = text[cursor:match.start()]
        pieces.append(plain)
        output_position += len(plain)
        token = tokens[int(match.group(1))]
        marker = format_marker(token["items"], style, number_map, works_by_id)
        token["final_marker"] = marker
        token["final_position"] = output_position
        pieces.append(marker)
        output_position += len(marker)
        cursor = match.end()
    pieces.append(text[cursor:])
    text = "".join(pieces)
    # Evidence/citation map follows actual document order, including repeated markers.
    for i, token in enumerate(sorted(tokens, key=lambda t: t["final_position"]), 1):
        marker = token.get("final_marker", "")
        position = token["final_position"]
        context = text[max(0, position - 220):position] + marker + text[position + len(marker):position + len(marker) + 60]
        token["citation_id"] = f"N{i:04d}"
        citation_records.append({"citation_id": token["citation_id"], "marker": marker,
                                 "work_ids": [x["work_id"] for x in token["items"]],
                                 "origin": token["origin"], "original_marker": token["raw"],
                                 "claim": token["claim"], "context": context,
                                 "evidence": token["evidence"],
                                 "semantic_status": ("source_evidence_recorded" if substantive_evidence(token["evidence"]) else
                                                     "not_semantically_reviewed")})
    # Agent reviews can bind to an exact claim anchor for existing citations too.
    for review in decisions.get("citation_reviews", []):
        anchor = review.get("anchor", "")
        citation_id = review.get("citation_id", "")
        matched = [c for c in citation_records if citation_id and c["citation_id"] == citation_id]
        if not citation_id:
            matched = [c for c in citation_records if anchor and anchor in c["context"]]
        if not matched:
            warnings.append("Citation review did not match a final citation: " + (citation_id or anchor[:100]))
            continue
        if len(matched) > 1 and not review.get("apply_to_all"):
            warnings.append("Ambiguous citation review left unapplied; use citation_id or set apply_to_all explicitly: " + anchor[:100])
            continue
        for citation in matched:
            raw_evidence = review.get("evidence", {})
            verdict = review.get("verdict", "")
            rationale = review.get("rationale", "")
            cited_record_ids = {rid for wid in citation["work_ids"]
                                for rid in works_by_id[wid].get("source_record_ids", [])}
            cited_work_ids = set(citation["work_ids"])
            supplied_record_ids = raw_evidence.get("record_ids") if isinstance(raw_evidence, dict) else None
            supplied_work_ids = raw_evidence.get("work_ids") if isinstance(raw_evidence, dict) else None
            inferred_binding = False
            if (isinstance(raw_evidence, dict) and not supplied_record_ids and not supplied_work_ids
                    and len(cited_work_ids) == 1):
                # A single cited work has no identity ambiguity. Infer and persist its
                # binding before checking the quote; multi-work markers stay explicit.
                raw_evidence = copy.deepcopy(raw_evidence)
                if cited_record_ids:
                    raw_evidence["record_ids"] = sorted(cited_record_ids)
                    supplied_record_ids = raw_evidence["record_ids"]
                else:
                    raw_evidence["work_ids"] = sorted(cited_work_ids)
                    supplied_work_ids = raw_evidence["work_ids"]
                inferred_binding = True
            evidence = evidence_check(raw_evidence, records)
            binding_valid, binding_error = False, ""
            if supplied_record_ids:
                if not isinstance(supplied_record_ids, list) or not all(isinstance(x, str) for x in supplied_record_ids):
                    binding_error = "record_ids must be a list of record ID strings"
                elif not set(supplied_record_ids).issubset(cited_record_ids):
                    binding_error = "evidence does not bind exclusively to the cited work's source records"
                else:
                    binding_valid = True
            elif supplied_work_ids:
                if not isinstance(supplied_work_ids, list) or not all(isinstance(x, str) for x in supplied_work_ids):
                    binding_error = "work_ids must be a list of work ID strings"
                elif not set(supplied_work_ids).issubset(cited_work_ids):
                    binding_error = "evidence does not bind exclusively to the cited work IDs"
                else:
                    binding_valid = True
            else:
                binding_error = "evidence has no explicit record_ids or work_ids binding"
            evidence["binding_check"] = ("inferred_single_cited_work" if inferred_binding and binding_valid else
                                          "bound_to_cited_work" if binding_valid else "invalid_binding")
            if binding_error:
                message = f"Citation review for {citation.get('citation_id', '')}: {binding_error}"
                if supplied_record_ids or supplied_work_ids:
                    errors.append(message)
                else:
                    warnings.append(message)
            citation["evidence"] = evidence
            citation["review_rationale"] = rationale
            if (verdict not in {"supports", "partially_supports", "contradicts", "not_relevant", "uncertain"}
                    or not rationale or not substantive_evidence(evidence) or not binding_valid):
                citation["semantic_status"] = "not_semantically_reviewed"
                warnings.append(f"Citation review for {citation['citation_id']} lacks a valid verdict, rationale, substantive evidence, or cited-record binding")
            else:
                citation["semantic_status"] = verdict
            if evidence.get("quote_check") == "quote_not_found":
                errors.append("Review quote not found for " + citation["citation_id"])

    def formatted_for(work_id: str) -> str:
        if work_id in format_overrides:
            return format_overrides[work_id]
        if bib_style == "custom":
            raise ValueError(f"Custom bibliography style requires a reasoned format override for {work_id}")
        return format_reference(works_by_id[work_id], bib_style)

    entries_text = []
    for wid in ordered:
        work = works_by_id[wid]
        formatted = formatted_for(wid)
        prefix = f"[{number_map[wid]}] " if style != "author-date" else ""
        entries_text.append(prefix + formatted)
    heading = decisions.get("style", {}).get("heading")
    section = locate_reference_section(text)
    if section:
        heading = heading or section["heading"]
        text = text[:section["content_start"]] + "\n" + "\n\n".join(entries_text) + "\n\n" + text[section["end"]:]
    else:
        if not heading:
            heading = "## 参考文献" if re.search(r"[\u3400-\u9fff]", text[:2000]) else "## References"
        text = text.rstrip() + "\n\n" + heading + "\n\n" + "\n\n".join(entries_text) + "\n"
    if not ordered:
        warnings.append("No cited or included works; bibliography is empty")

    output.mkdir(parents=True, exist_ok=True)
    manuscript_name = "manuscript.docx" if fmt == "docx" else "manuscript.md" if fmt == "markdown" else "manuscript.txt"
    manuscript_out = output / manuscript_name
    if fmt == "docx":
        write_updated_docx(manuscript_path, text, manuscript_out, superscript=style == "numeric-superscript")
        # Audit the actual ZIP/XML artifact rather than assuming the in-memory text was written.
        actual_docx_text, _ = read_manuscript(manuscript_out)
        expected_docx_text = re.sub(r"</?sup>", "", text) if style == "numeric-superscript" else text
        if actual_docx_text != expected_docx_text:
            errors.append("DOCX round-trip text mismatch; output is marked partial and requires manual inspection")
        (output / "manuscript.md").write_text(text, encoding="utf-8")
        _, render_warnings = render_docx(manuscript_out, output)
        warnings.extend(render_warnings)
    else:
        manuscript_out.write_text(text, encoding="utf-8", newline="\n")
    references_md = ("## References\n\n" + "\n\n".join(entries_text) + "\n") if entries_text else "## References\n\n"
    (output / "references.md").write_text(references_md, encoding="utf-8")
    ref_json = []
    for wid in ordered:
        item = public_work(works_by_id[wid])
        item.update({"number": number_map[wid], "formatted": formatted_for(wid),
                     "cited": any(wid in token_work_ids for token_work_ids in
                                  [[x["work_id"] for x in t["items"]] for t in tokens])})
        ref_json.append(item)
    legacy_exports = [w["work_id"] for w in (works_by_id[x] for x in ordered) if w.get("legacy")]
    dump(output / "references.json", {"style": bib_style, "citation_style": style,
                                      "references": ref_json, "old_to_new_numbers": old_new_map,
                                      "bibtex_omitted_legacy_entries": legacy_exports})
    (output / "references.bib").write_text(as_bibtex([works_by_id[x] for x in ordered]), encoding="utf-8")

    # Independent structural audit uses the final artifact, not the intermediate token list.
    final_section = locate_reference_section(text)
    final_entries = parse_reference_entries(text[final_section["content_start"]:final_section["end"]]) if final_section else []
    final_raw = raw_citations(text)
    final_numbers = []
    for citation in final_raw:
        if citation["kind"] in {"numeric", "superscript"}:
            content = re.sub(r"<sup>|\]|</sup>|\[", "", citation["marker"], flags=re.I)
            try:
                final_numbers.extend(int(x) for x in expand_numeric(content))
            except ValueError:
                pass
    if style != "author-date":
        expected = set(range(1, len(ordered) + 1))
        if set(final_numbers) - expected:
            errors.append("Final manuscript has citation numbers outside the bibliography")
        cited_work_ids = {item["work_id"] for token in tokens for item in token["items"]}
        expected_cited = {number_map[wid] for wid in cited_work_ids}
        if expected_cited - set(final_numbers):
            errors.append("One or more cited works are missing from final in-text citation markers")
        first_seen = []
        for number in final_numbers:
            if number not in first_seen:
                first_seen.append(number)
        if first_seen != sorted(first_seen):
            errors.append("Numeric citations are not numbered by first appearance")
        if style != "author-date" and len(final_entries) != len(ordered):
            errors.append(f"Bibliography count {len(final_entries)} != synchronized work count {len(ordered)}")
    if "{{cite:" in text or TOKEN_RE.search(text):
        errors.append("Unprocessed citation placeholder remains")
    unresolved_semantic = [c["citation_id"] for c in citation_records
                           if c["semantic_status"] == "not_semantically_reviewed"]
    if unresolved_semantic:
        warnings.append(f"{len(unresolved_semantic)} citation occurrence(s) lack substantive source evidence or semantic review")
    non_supportive = [c for c in citation_records if c["semantic_status"] in {
        "partially_supports", "contradicts", "not_relevant", "uncertain"}]
    if non_supportive:
        verdict_counts = {verdict: sum(c["semantic_status"] == verdict for c in non_supportive)
                          for verdict in ("partially_supports", "contradicts", "not_relevant", "uncertain")}
        detail = ", ".join(f"{key}={value}" for key, value in verdict_counts.items() if value)
        warnings.append(f"Semantic review requires follow-up ({detail}); these verdicts are not supporting evidence")
    conflict_works = [{"work_id": w["work_id"], "conflicts": w["metadata_conflicts"]}
                      for w in works if w.get("metadata_conflicts")]
    if conflict_works:
        warnings.append(f"{len(conflict_works)} merged work(s) contain retained metadata conflicts")
    missing_metadata = [{"work_id": works_by_id[x]["work_id"],
                         "missing": [f for f in ("title", "year", "authors") if not works_by_id[x].get(f)]}
                        for x in ordered if not works_by_id[x].get("legacy") and
                        any(not works_by_id[x].get(f) for f in ("title", "year", "authors"))]
    if missing_metadata:
        warnings.append(f"{len(missing_metadata)} bibliographic record(s) lack title, year, or authors")
    if legacy_exports:
        warnings.append(f"{len(legacy_exports)} legacy entrie(s) are preserved in references.md/json but omitted from BibTeX because no structured metadata were available")
    verification = load_json(Path(args.work) / "verification.json", {})
    verification_by_record = {x.get("record_id"): x for x in verification.get("results", [])} if isinstance(verification, dict) else {}
    if verification_by_record:
        dump(output / "verification.json", verification)
        mismatch_count = sum(x.get("title_status") == "mismatch" for x in verification_by_record.values())
        if mismatch_count:
            warnings.append(f"Crossref title mismatch reported for {mismatch_count} record(s); inspect verification.json")
    sources = [{"work_id": w["work_id"], "source_record_ids": w.get("source_record_ids", []),
                "source_files": w.get("source_files", []), "doi": w.get("doi", ""),
                "verification": ([verification_by_record[rid] for rid in w.get("source_record_ids", [])
                                  if rid in verification_by_record] or "supplied_record_only")}
               for w in works_by_id.values()]
    uncertainties = list(warnings)
    audit = {"case_id": case_identifier(case), "status": "failed" if errors else "checked",
             "errors": errors, "warnings": warnings, "counts": {
                 "input_records": len(records), "canonical_works": len(works),
                 "bibliography_entries": len(ordered), "citation_occurrences": len(tokens),
                 "legacy_entries": sum(bool(w.get("legacy")) for w in works),
                 "semantic_unreviewed_occurrences": len(unresolved_semantic)},
             "old_to_new_numbers": old_new_map, "citation_map": citation_records,
             "metadata_conflicts": conflict_works, "missing_metadata": missing_metadata,
             "limitations": ["A supplied record establishes provenance, not external existence or claim support.",
                              "Legacy entries are preserved verbatim and remain unverified.",
                              "DOCX headers, footnotes, endnotes, comments, and text boxes require separate review if present."]}
    dump(output / "audit.json", audit)
    evidence_lines = ["# Citation evidence and change log", "",
                      "Statuses describe the evidence actually available; no external verification is implied.", ""]
    for citation in citation_records:
        evidence_lines.extend([f"## {citation['citation_id']} — {citation['marker']}", "",
                               f"- Works: {', '.join(citation['work_ids'])}",
                               f"- Origin: {citation['origin']}",
                               f"- Semantic status: {citation['semantic_status']}",
                               f"- Context: {citation['context']}", ""])
        if citation["evidence"]:
            evidence_lines.append("```json")
            evidence_lines.append(json.dumps(citation["evidence"], ensure_ascii=False, indent=2)[:4000])
            evidence_lines.extend(["```", ""])
    (output / "evidence.md").write_text("\n".join(evidence_lines), encoding="utf-8")
    core = {"primary_result": {"manuscript": manuscript_name, "references": "references.md",
                                "citation_occurrences": len(tokens), "bibliography_entries": len(ordered)},
            "numbering": old_new_map}
    finalise_result(case, output, core, sources, uncertainties, changes, audit)
    print(json.dumps({"status": "applied" if not errors else "applied_with_errors",
                      "manuscript": manuscript_name, "references": len(ordered),
                      "citation_occurrences": len(tokens), "errors": errors,
                      "warnings": warnings}, ensure_ascii=False, indent=2))
    return 2 if errors else 0


def command_finalize(args: argparse.Namespace) -> int:
    work, output = Path(args.work), Path(args.output)
    case = load_json(args.case, {})
    audit = load_json(output / "audit.json", {})
    draft = load_json(args.draft, {}) if args.draft else {}
    if not isinstance(draft, dict):
        raise ValueError("Result draft must be a JSON object")
    # Apply already stored generated provenance. Do not feed stale standard fields back
    # after the draft; a corrective contract draft must retain its declared types.
    result = finalise_result(case, output, draft, audit=audit)
    props = contract_properties(case.get("output_contract", {}))
    status_fields = [name for name in ("status", "processing_status") if name in props]
    status_values = [result.get(name) for name in status_fields or ["status"]]
    if result.get("runtime_status"):
        status_values.append(result["runtime_status"])
    success = {"complete", "complete_with_uncertainty", "completed", "success"}
    effective_status = status_values[0] if status_values and all(x in success for x in status_values) else "partial"
    print(json.dumps({"status": effective_status, "case_id": result.get("case_id"),
                      "output": str(output / "result.json")}, ensure_ascii=False, indent=2))
    return 0 if effective_status in success else 2


def command_verify(args: argparse.Namespace) -> int:
    """Optional Crossref DOI check; syntax is never reported as existence verification."""
    import time
    import urllib.error
    import urllib.parse
    import urllib.request
    work = Path(args.work)
    records = load_json(work / "records.json", {}).get("records", [])
    selected_ids = set(args.record_id or [])
    if selected_ids:
        records = [r for r in records if r["record_id"] in selected_ids]
    results, started, attempted = [], time.monotonic(), 0
    for rec in records:
        doi = rec.get("doi")
        remaining = args.deadline - (time.monotonic() - started)
        if not valid_doi(doi):
            results.append({"record_id": rec["record_id"], "status": "no_valid_doi"})
        elif attempted >= args.max_records or remaining <= 0:
            results.append({"record_id": rec["record_id"], "doi": doi, "status": "not_checked_budget"})
        else:
            attempted += 1
            url = "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="")
            request = urllib.request.Request(url, headers={"User-Agent": "RefGate/1.0 (reference verification)"})
            try:
                # Do not let the final per-request timeout overrun the overall budget.
                request_timeout = max(0.001, min(args.timeout, remaining))
                with urllib.request.urlopen(request, timeout=request_timeout) as response:
                    message = json.load(response).get("message", {})
                remote_title = clean_crossref_title(message.get("title"))
                supplied_title, remote_norm = norm_title(rec.get("title")), norm_title(remote_title)
                title_status = "unknown" if not supplied_title or not remote_norm else "match" if supplied_title == remote_norm else "mismatch"
                results.append({"record_id": rec["record_id"], "doi": doi, "status": "resolved",
                                "title_status": title_status, "crossref_title": remote_title,
                                "crossref_type": message.get("type", ""),
                                "crossref_url": message.get("URL", "")})
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as exc:
                results.append({"record_id": rec["record_id"], "doi": doi,
                                "status": "unresolved", "error": str(exc)[:300]})
        dump(work / "verification.json", {"source": "Crossref API", "results": results,
                 "limitations": "DOI resolution validates metadata only; exact normalized titles are compared. Claim support still requires source text."})
    print(json.dumps({"checked": len(results), "resolved": sum(x["status"] == "resolved" for x in results),
                      "output": str(work / "verification.json")}, ensure_ascii=False, indent=2))
    return 0


def clean_crossref_title(value: Any) -> str:
    if isinstance(value, list):
        return str(value[0]) if value else ""
    return str(value or "")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Evidence-constrained reference and citation manager")
    sub = parser.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect", help="Inventory actual case files and create early outputs")
    inspect.add_argument("--case", default="/input/case.json")
    inspect.add_argument("--input-dir", default="/input")
    inspect.add_argument("--work", default="/app/work")
    inspect.add_argument("--output", default="/app/output")
    inspect.add_argument("--manuscript", default="")
    inspect.add_argument("--library", action="append")
    inspect.set_defaults(func=command_inspect)
    apply = sub.add_parser("apply", help="Apply evidence-backed decisions and synchronize references")
    apply.add_argument("--case", default="/input/case.json")
    apply.add_argument("--work", default="/app/work")
    apply.add_argument("--output", default="/app/output")
    apply.add_argument("--decisions", required=True)
    apply.add_argument("--manuscript", default="")
    apply.set_defaults(func=command_apply)
    verify = sub.add_parser("verify", help="Optional online DOI/metadata verification via Crossref")
    verify.add_argument("--work", default="/app/work")
    verify.add_argument("--timeout", type=float, default=5.0)
    verify.add_argument("--max-records", type=int, default=30)
    verify.add_argument("--deadline", type=float, default=60.0, help="Overall network time budget in seconds")
    verify.add_argument("--record-id", action="append", help="Verify only selected record; repeatable")
    verify.set_defaults(func=command_verify)
    final = sub.add_parser("finalize", help="Merge actual output_contract fields and validate completion")
    final.add_argument("--case", default="/input/case.json")
    final.add_argument("--work", default="/app/work")
    final.add_argument("--output", default="/app/output")
    final.add_argument("--draft", default="")
    final.set_defaults(func=command_finalize)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        return args.func(args)
    except (OSError, ValueError, KeyError, json.JSONDecodeError, ET.ParseError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
