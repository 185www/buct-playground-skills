#!/usr/bin/env python3
"""Independent source-locator and speaking-time readback for R2.

This module deliberately opens the declared source again instead of trusting page
records emitted by the adapter. It uses only the Python standard library plus the
already documented Poppler commands for PDF page/text checks.
"""
from __future__ import annotations

import hashlib
import json
import math
import posixpath
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"p": P, "a": A, "r": R}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _normal(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _canonical(text: str) -> str:
    return "".join(x.lower() for x in (text or "") if x.isalnum())


def _resolve_source(value: str, root: Path, explicit_source: Path) -> tuple[Path | None, str | None]:
    raw = Path(value)
    candidates: list[Path] = []
    if raw.is_absolute() and raw.is_file():
        candidates.append(raw.resolve())
    relative = (root / raw).resolve()
    if relative.is_file():
        candidates.append(relative)
    if explicit_source.name == value:
        candidates.append(explicit_source.resolve())
    matches = sorted(x.resolve() for x in root.rglob("*") if x.is_file() and x.name == value)
    candidates.extend(matches)
    unique = list(dict.fromkeys(candidates))
    if len(unique) == 1:
        return unique[0], None
    if len(unique) > 1:
        return None, "ambiguous source name resolves to multiple actual files"
    return None, "declared source does not resolve to an actual input file"


def _rels_name(part: str) -> str:
    return posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")


def _resolve_target(part: str, target: str) -> str:
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    return posixpath.normpath(posixpath.join(posixpath.dirname(part), target))


def _reachable_parts(files: dict[str, bytes], start: str, depth: int = 3) -> set[str]:
    seen = {start}
    frontier = [(start, 0)]
    while frontier:
        part, level = frontier.pop(0)
        if level >= depth or _rels_name(part) not in files:
            continue
        try:
            root = ET.fromstring(files[_rels_name(part)])
        except ET.ParseError:
            continue
        for rel in root:
            if rel.get("TargetMode") == "External":
                continue
            target = _resolve_target(part, rel.get("Target", ""))
            if target not in seen:
                seen.add(target)
                frontier.append((target, level + 1))
    return seen


def _xlsx_cells(files: dict[str, bytes], embedding: str, cell_range: str) -> tuple[bool, str]:
    """Read the actual worksheet XML and require every cell in a small A1 range."""
    match = re.fullmatch(r"(?:'([^']+)'|([^!]+))!(\$?[A-Z]{1,3}\$?\d+)(?::(\$?[A-Z]{1,3}\$?\d+))?", cell_range.strip())
    if not match:
        return False, "invalid A1 locator"
    sheet_name = match.group(1) or match.group(2)
    with zipfile.ZipFile(__import__("io").BytesIO(files[embedding])) as book:
        workbook = ET.fromstring(book.read("xl/workbook.xml"))
        rels = ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
        relmap = {x.get("Id"): x.get("Target", "") for x in rels}
        target = None
        spreadsheet_ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        for sheet in workbook.findall(".//{%s}sheet" % spreadsheet_ns):
            if sheet.get("name") == sheet_name:
                target = relmap.get(sheet.get("{%s}id" % R))
                break
        if not target:
            return False, "worksheet not found"
        worksheet = posixpath.normpath(posixpath.join("xl", target)) if not target.startswith("/") else target.lstrip("/")
        if worksheet not in book.namelist():
            return False, "worksheet part not found"
        xml = ET.fromstring(book.read(worksheet))
        present = {x.get("r") for x in xml.findall(".//{%s}c" % spreadsheet_ns)}

    def split(cell: str) -> tuple[int, int]:
        cell = cell.replace("$", "")
        m = re.fullmatch(r"([A-Z]+)(\d+)", cell)
        letters, row = m.group(1), int(m.group(2))
        column = 0
        for char in letters:
            column = column * 26 + ord(char) - 64
        return column, row

    start, end = split(match.group(3)), split(match.group(4) or match.group(3))
    expected = []
    for row in range(min(start[1], end[1]), max(start[1], end[1]) + 1):
        for col in range(min(start[0], end[0]), max(start[0], end[0]) + 1):
            n, letters = col, ""
            while n:
                n, rem = divmod(n - 1, 26)
                letters = chr(65 + rem) + letters
            expected.append("%s%d" % (letters, row))
    missing = [x for x in expected if x not in present]
    return not missing, ("missing cells " + ",".join(missing) if missing else "worksheet cells present")


def _validate_pptx(path: Path, locator: str, quote: str, page: int) -> tuple[list[str], str]:
    errors: list[str] = []
    with zipfile.ZipFile(path) as archive:
        files = {name: archive.read(name) for name in archive.namelist() if not name.endswith("/")}
    slide_matches = re.findall(r"(?:ppt/slides/)?slide(\d+)\.xml", locator)
    if slide_matches and any(int(x) != page for x in slide_matches):
        errors.append("locator points to source slide %s instead of declared page %d" % (",".join(slide_matches), page))
    slide_part = "ppt/slides/slide%d.xml" % page
    if slide_part not in files:
        return ["declared source slide part is missing"], ""
    reachable = _reachable_parts(files, slide_part)
    part_tokens = re.findall(r"ppt/(?:slides|notesSlides|charts|media|embeddings)/[A-Za-z0-9_.-]+", locator)
    for part in part_tokens:
        if part not in files:
            errors.append("located OOXML part does not exist: " + part)
        elif not part.startswith("ppt/slides/") and part not in reachable:
            errors.append("located part is not reachable from declared source slide: " + part)
    # Shorthand slideN.xml shape references are checked against actual cNvPr IDs.
    shape_match = re.search(r"shapes?\s+([0-9, -]+)", locator)
    if shape_match:
        root = ET.fromstring(files[slide_part])
        actual = {x.get("id") for x in root.findall(".//p:cNvPr", NS)}
        requested = [x for x in shape_match.group(1).replace(" ", "").split(",") if x]
        for shape_id in requested:
            if shape_id not in actual:
                errors.append("shape %s is absent from source slide %d" % (shape_id, page))
    cell_scope = re.split(r"\.(?:xlsx|xlsm)\b", locator, flags=re.I)[-1]
    cell_match = re.search(r"((?:'[^']+'|[A-Za-z0-9_ ]+)!\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?)", cell_scope)
    if not (slide_matches or part_tokens or shape_match or cell_match):
        errors.append("PPTX evidence locator must name a slide part, shape ID, reachable part, or workbook cell")
    if cell_match:
        embeddings = [x for x in part_tokens if x.endswith((".xlsx", ".xlsm"))]
        if not embeddings:
            errors.append("cell locator has no declared workbook part")
        else:
            ok, detail = _xlsx_cells(files, embeddings[0], cell_match.group(1))
            if not ok:
                errors.append("workbook readback failed: " + detail)
    root = ET.fromstring(files[slide_part])
    page_text = _normal(" ".join((x.text or "") for x in root.findall(".//a:t", NS)))
    if quote and _normal(quote) not in page_text:
        errors.append("quote is not present on the declared source slide")
    return errors, page_text[:240]


def _pdf_pages(path: Path) -> int:
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        run = subprocess.run([pdfinfo, str(path)], text=True, capture_output=True, timeout=30)
        match = re.search(r"^Pages:\s+(\d+)", run.stdout, re.M)
        if run.returncode == 0 and match:
            return int(match.group(1))
    data = path.read_bytes()
    return len(re.findall(rb"/Type\s*/Page(?!s)\b", data))


def _validate_pdf(path: Path, locator: str, quote: str) -> tuple[list[str], str]:
    errors: list[str] = []
    count = _pdf_pages(path)
    match = re.search(r"(?:pdf\s*)?(?:pages?|pp?\.)\s*(\d+)(?:\s*[-–]\s*(\d+))?", locator, re.I)
    if not match:
        return ["PDF evidence locator must name an actual page or page range"], ""
    first, last = int(match.group(1)), int(match.group(2) or match.group(1))
    if first < 1 or last < first or last > count:
        errors.append("PDF page locator %d-%s is outside actual 1-%d" % (first, last, count))
        return errors, ""
    excerpt = ""
    if quote:
        pdftotext = shutil.which("pdftotext")
        if not pdftotext:
            errors.append("PDF quote cannot be read back because pdftotext is unavailable")
        else:
            run = subprocess.run([pdftotext, "-f", str(first), "-l", str(last), str(path), "-"],
                                 text=True, capture_output=True, timeout=60)
            if run.returncode != 0:
                errors.append("PDF page text readback failed")
            else:
                excerpt = _normal(run.stdout)
                if _normal(quote) not in excerpt:
                    errors.append("quote is not present on the declared PDF page(s)")
    return errors, excerpt[:240]


def _validate_text(path: Path, locator: str, quote: str) -> tuple[list[str], str]:
    errors: list[str] = []
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    line_match = re.search(r"(?:lines?|L)\s*(\d+)(?:\s*[-–]\s*(?:L)?(\d+))?", locator, re.I)
    scope = text
    if line_match:
        first, last = int(line_match.group(1)), int(line_match.group(2) or line_match.group(1))
        if first < 1 or last < first or last > len(lines):
            errors.append("text line locator is outside the actual source")
        else:
            scope = "\n".join(lines[first - 1:last])
    else:
        # Labels such as Fig. 1 caption A-C are anchored by an actually present
        # figure/table/method/result label; a wholly absent section label is rejected.
        canonical_locator = _canonical(locator)
        if canonical_locator not in _canonical(text):
            anchor = re.match(r"\s*((?:fig(?:ure)?|table|methods?|results?|limitations?|conclusions?|sections?)\s*\d*)", locator, re.I)
            if not anchor or _canonical(anchor.group(1)) not in _canonical(text):
                errors.append("text source locator/label is not present in the actual source")
    if quote and _normal(quote) not in _normal(scope):
        errors.append("quote is not present in the declared text locator scope")
    return errors, _normal(scope)[:240]


def validate_page_evidence(plan: dict[str, Any], source_path: str | Path,
                           case_path: str | Path, page_count: int) -> dict[str, Any]:
    root = Path(case_path).resolve().parent
    source = Path(source_path).resolve()
    supplied = plan.get("page_evidence") or {}
    errors: list[str] = []
    warnings: list[str] = []
    records: list[dict[str, Any]] = []
    if not isinstance(supplied, dict):
        return {"valid": False, "errors": ["page_evidence must be an object keyed by page number"],
                "warnings": [], "records": [], "coverage": []}
    if not supplied:
        warnings.append("no page evidence supplied; result must remain partial")
    for page in range(1, page_count + 1):
        items = supplied.get(str(page), supplied.get(page))
        if supplied and not items:
            errors.append("page %d is missing from non-empty page_evidence" % page)
            continue
        for item in items or []:
            if not isinstance(item, dict) or not isinstance(item.get("source"), str) or not isinstance(item.get("locator"), str):
                errors.append("page %d evidence must contain string source and locator" % page)
                continue
            declared, locator = item["source"], item["locator"]
            path, resolution_error = _resolve_source(declared, root, source)
            record = {"slide_number": page, "source": declared, "locator": locator, "verified": False}
            if resolution_error:
                errors.append("page %d source %r: %s" % (page, declared, resolution_error))
                record["error"] = resolution_error
                records.append(record)
                continue
            record["resolved_source"] = str(path)
            record["source_sha256"] = _sha256(path)
            quote = item.get("quote", "") if isinstance(item.get("quote", ""), str) else ""
            try:
                if path.suffix.lower() in {".pptx", ".potx"}:
                    item_errors, excerpt = _validate_pptx(path, locator, quote, page)
                elif path.suffix.lower() == ".pdf":
                    item_errors, excerpt = _validate_pdf(path, locator, quote)
                elif path.suffix.lower() in {".md", ".txt", ".csv", ".json"}:
                    item_errors, excerpt = _validate_text(path, locator, quote)
                else:
                    item_errors, excerpt = ["unsupported evidence source type; declare a readable PPTX/PDF/text source"], ""
            except (OSError, ValueError, KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
                item_errors, excerpt = ["source readback failed: %s: %s" % (type(exc).__name__, exc)], ""
            record["readback_excerpt"] = excerpt
            record["verified"] = not item_errors
            if item_errors:
                record["errors"] = item_errors
                errors.extend("page %d source %r: %s" % (page, declared, x) for x in item_errors)
            records.append(record)
    return {"valid": not errors, "errors": errors, "warnings": warnings, "records": records,
            "coverage": sorted({x["slide_number"] for x in records if x.get("verified")})}


def validate_time_plan(plan: dict[str, Any], page_records: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate explicit non-uniform timing or derive and persist a bounded estimate."""
    errors: list[str] = []
    warnings: list[str] = []
    count = len(page_records)
    total_minutes = plan.get("total_minutes", plan.get("total_time_minutes"))
    if not isinstance(total_minutes, (int, float)) or isinstance(total_minutes, bool) or not math.isfinite(float(total_minutes)) or total_minutes <= 0:
        return {"valid": False, "errors": ["a positive finite total_minutes is required for page timing"],
                "warnings": [], "total_seconds": None, "mode": "invalid"}
    expected = float(total_minutes) * 60
    supplied = plan.get("page_time_seconds")
    generated_default = plan.get("time_allocation_mode") == "content_weighted_default"
    if supplied is not None:
        if not isinstance(supplied, dict):
            errors.append("page_time_seconds must be an object keyed by every page number")
            supplied = {}
        expected_keys = {str(x) for x in range(1, count + 1)}
        actual_keys = {str(x) for x in supplied}
        for key in sorted(expected_keys - actual_keys):
            errors.append("page %s is missing from page_time_seconds" % key)
        for key in sorted(actual_keys - expected_keys):
            errors.append("page_time_seconds contains non-existent page %s" % key)
        values: dict[str, float] = {}
        for key in sorted(expected_keys & actual_keys, key=int):
            value = supplied.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value <= 0:
                errors.append("page %s time must be a positive finite number" % key)
            else:
                values[key] = float(value)
        actual_total = sum(values.values())
        if not math.isclose(actual_total, expected, rel_tol=0, abs_tol=0.11):
            errors.append("page times total %.3f s differs from frozen total %.3f s" % (actual_total, expected))
        mode = "content_weighted_default" if generated_default else ("reviewed_nonuniform_plan" if len(set(values.values())) > 1 else "reviewed_uniform_plan")
    else:
        # Content weighting is deterministic and bounded; it is not represented as rehearsal timing.
        weights = []
        for record in page_records:
            text_length = len(record.get("source_text", ""))
            objects = len(record.get("ordinary_shape_fallbacks", []))
            weights.append(1.0 + min(2.5, text_length / 350.0) + min(1.0, objects * 0.08))
        total_weight = sum(weights) or 1
        raw = [expected * x / total_weight for x in weights]
        rounded = [round(x, 1) for x in raw]
        if rounded:
            rounded[-1] = round(rounded[-1] + expected - sum(rounded), 1)
        values = {str(i): value for i, value in enumerate(rounded, 1)}
        plan["page_time_seconds"] = values
        plan["time_allocation_mode"] = "content_weighted_default"
        mode = "content_weighted_default"
    notes = ["page speaking times are deterministic content-weighted estimates, not measured rehearsals"] if supplied is None or generated_default else []
    if not errors:
        for record in page_records:
            value = values[str(record["slide_number"])]
            record["time_seconds_estimate"] = value
            record["time_allocation_validated"] = True
            record["time_allocation_source"] = mode
        plan["time_allocation_validated"] = True
    else:
        plan["time_allocation_validated"] = False
        for record in page_records:
            record["time_allocation_validated"] = False
    return {"valid": not errors, "errors": errors, "warnings": warnings, "notes": notes,
            "expected_total_seconds": expected, "actual_total_seconds": sum(values.values()),
            "mode": mode, "page_time_seconds": values}
