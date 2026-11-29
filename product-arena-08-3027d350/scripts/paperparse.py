#!/usr/bin/env python3
"""Evidence-preserving scientific PDF extraction with PyMuPDF/Poppler fallbacks.

No network access or case-specific data is used. Python standard library is sufficient
for contract handling; PyMuPDF enables geometry, tables and rendering. Poppler provides
a text-layer fallback. OCR is opt-in/automatic only for pages without a usable layer.
"""
from __future__ import annotations

import argparse
import copy
import csv
import datetime as dt
import difflib
import hashlib
import html
import io
import json
import math
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any, Iterable
from xml.etree import ElementTree as ET

VERSION = "1.1.1"
AUTO_KEYS = {
    "documents", "document", "pages", "blocks", "sections", "tables", "figures",
    "formulas", "references", "headers_footers", "footnotes", "cross_page_links", "full_text",
    "normalized_full_text", "metadata", "sources", "parser", "artifacts",
}
MATH_CHARS = set("=±×÷∑∏∫√∞≈≠≤≥→∂∇∈∉⊂⊃∪∩")
CAPTION_RE = re.compile(
    r"^\s*((?:Extended\s+Data\s+)?(?:Fig(?:ure)?\.?|Table|Box|Scheme|Chart)|"
    r"Supplementary\s+(?:Fig(?:ure)?\.?|Table))\s*([A-Z]?\d+[A-Za-z]?)\b", re.I)
SECTION_RE = re.compile(r"^\s*(\d+(?:\.\d+){0,5})[.)]?\s+(?=[A-Za-z\u4e00-\u9fff])\S*")
REFERENCE_RE = re.compile(r"^\s*(?:\[(\d+)\]|(\d+)\.)(?:\s+|$)")
LIGATURES = str.maketrans({"ﬀ":"ff", "ﬁ":"fi", "ﬂ":"fl", "ﬃ":"ffi", "ﬄ":"ffl", "ﬅ":"st", "ﬆ":"st"})


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def dump(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def strict_load(path: Path) -> Any:
    """Finalize must never replace a valid result because an input is corrupt."""
    return json.loads(path.read_text(encoding="utf-8"))


def deep_merge(base: Any, patch: Any) -> Any:
    if isinstance(base, dict) and isinstance(patch, dict):
        result = copy.deepcopy(base)
        for key, value in patch.items():
            result[key] = deep_merge(result[key], value) if key in result else copy.deepcopy(value)
        return result
    return copy.deepcopy(patch)


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text.translate(LIGATURES))
    return re.sub(r"\s+", " ", text).strip()


def search_norm(text: str) -> str:
    # Search-only normalization. Raw source text is never overwritten.
    text = norm(text).replace("\u00ad", "")
    return re.sub(r"(?<=\w)-\s+(?=[a-z])", "", text)


def bbox(values: Iterable[float]) -> list[float]:
    return [round(float(x), 3) for x in values]


def union(boxes: Iterable[list[float]]) -> list[float]:
    boxes = list(boxes)
    if not boxes:
        return [0, 0, 0, 0]
    return bbox([min(b[0] for b in boxes), min(b[1] for b in boxes),
                 max(b[2] for b in boxes), max(b[3] for b in boxes)])


def overlap(a: list[float], b: list[float]) -> float:
    x = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    y = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    area = x * y
    den = max(1e-9, (a[2]-a[0]) * (a[3]-a[1]))
    return area / den


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def schema_value(spec: Any) -> Any:
    """Create placeholders only; never copy schema examples into an answer.

    JSON Schema ``allOf`` is common in generated case contracts. Merge its
    placeholder objects instead of silently dropping those fields. Branch choice
    for oneOf/anyOf remains an Agent decision, so no arbitrary branch is emitted.
    """
    if not isinstance(spec, dict):
        return None
    if isinstance(spec.get("allOf"), list):
        combined: Any = {}
        for part in spec["allOf"]:
            value = schema_value(part)
            if isinstance(value, dict) and isinstance(combined, dict):
                combined = deep_merge(combined, value)
            elif value is not None and combined == {}:
                combined = value
        own = {k: v for k, v in spec.items() if k != "allOf"}
        if own:
            own_value = schema_value(own)
            if isinstance(own_value, dict) and isinstance(combined, dict):
                combined = deep_merge(combined, own_value)
            elif own_value is not None:
                combined = own_value
        return combined
    if "const" in spec:
        return copy.deepcopy(spec["const"])
    if "default" in spec:
        return copy.deepcopy(spec["default"])
    typ = spec.get("type")
    if isinstance(typ, list):
        typ = next((x for x in typ if x != "null"), "null")
    if typ == "object" or "properties" in spec:
        result = {k: schema_value(v) for k, v in spec.get("properties", {}).items()}
        for key in spec.get("required", []):
            if isinstance(key, str):
                result.setdefault(key, None)
        return result
    if typ == "array":
        return []
    if typ in ("string", "number", "integer", "boolean"):
        return None
    if "fields" in spec and isinstance(spec["fields"], dict):
        return {k: schema_value(v) for k, v in spec["fields"].items()}
    return None


def contract_skeleton(case: dict[str, Any]) -> dict[str, Any]:
    contract = case.get("output_contract", {})
    if isinstance(contract, list):
        return {(str(x.get("name")) if isinstance(x, dict) and x.get("name") else str(x)): schema_value(x) for x in contract}
    if not isinstance(contract, dict):
        return {}
    if "properties" in contract or contract.get("type") == "object" or "allOf" in contract:
        value = schema_value(contract)
        return value if isinstance(value, dict) else {}
    if isinstance(contract.get("fields"), dict):
        return {k: schema_value(v) for k, v in contract["fields"].items()}
    if isinstance(contract.get("fields"), list):
        return {str(v["name"]): schema_value(v) for v in contract["fields"] if isinstance(v, dict) and v.get("name")}
    if isinstance(contract.get("required"), list) and not contract["required"]:
        return {}
    # Some interfaces use {field_name: field_schema_or_description}.
    reserved = {"description", "title", "$schema", "additionalProperties", "required"}
    result = {k: schema_value(v) for k, v in contract.items() if k not in reserved}
    for key in contract.get("required", []):
        if isinstance(key, str):
            result.setdefault(key, None)
    return result


def find_pdfs(case: Any, input_root: Path) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[Path] = set()

    def add(path: Path, sid: str | None = None) -> None:
        try:
            resolved = path.resolve()
        except OSError:
            return
        if resolved in seen or not resolved.is_file() or resolved.suffix.lower() != ".pdf":
            return
        seen.add(resolved)
        found.append({"source_id": sid or f"d{len(found)+1:02d}", "path": str(resolved)})

    def walk(obj: Any, sid: str | None = None, key: str = "") -> None:
        if isinstance(obj, dict):
            local_sid = next((str(obj[k]) for k in ("source_id", "document_id", "id")
                              if isinstance(obj.get(k), (str, int))), sid)
            for k, v in obj.items():
                walk(v, local_sid, k)
        elif isinstance(obj, list):
            for v in obj:
                walk(v, sid, key)
        elif isinstance(obj, str) and ".pdf" in obj.lower():
            candidate = obj.split("#", 1)[0].split("?", 1)[0]
            if "://" in candidate:
                return
            p = Path(candidate)
            choices = [p] if p.is_absolute() else [input_root / p, input_root / p.name]
            for choice in choices:
                if choice.is_file():
                    add(choice, sid)
                    break
    walk(case)
    if input_root.is_dir():
        for p in sorted(input_root.rglob("*.pdf")):
            add(p)
    return found


def import_fitz():
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        try:
            import fitz
            return fitz
        except ImportError:
            return None


def marked_spans(spans: list[dict[str, Any]]) -> str:
    if not spans:
        return ""
    sizes = [s["size"] for s in spans if s.get("text", "").strip() and s["size"] > 0]
    base = statistics.median(sizes) if sizes else 1.0
    out: list[str] = []
    previous_base = base
    for s in spans:
        text = s.get("text", "")
        if not text:
            continue
        size = float(s.get("size") or base)
        flags = int(s.get("flags") or 0)
        origin = s.get("origin") or [0, 0]
        # Infer only in the separate marked_text field; raw text stays unchanged.
        kind = ""
        if size < 0.82 * previous_base and text.strip():
            dy = float(origin[1]) - float(s.get("line_baseline", origin[1]))
            if flags & 1 or dy < -0.12 * previous_base:
                kind = "^"
            elif dy > 0.08 * previous_base:
                kind = "_"
        if kind:
            out.append(kind + "{" + text + "}")
        else:
            out.append(text)
        if size >= 0.82 * base and text.strip():
            previous_base = size
    return "".join(out)


def line_from_spans(spans: list[dict[str, Any]], line: dict[str, Any], page: int, index: int) -> dict[str, Any]:
    clean = []
    for s in spans:
        item = {k: s.get(k) for k in ("text", "size", "font", "flags", "origin")}
        item["bbox"] = bbox(s.get("bbox", [0, 0, 0, 0]))
        item["size"] = round(float(s.get("size") or 0), 3)
        item["line_baseline"] = statistics.median(
            [float(x.get("origin", [0, 0])[1]) for x in spans if float(x.get("size") or 0) >=
             statistics.median([float(y.get("size") or 0) for y in spans]) * .82]
        ) if spans else 0
        clean.append(item)
    text = "".join(s.get("text", "") for s in clean)
    sizes = [s["size"] for s in clean if s["text"].strip() and s["size"] > 0]
    return {
        "id": f"l{page:04d}{index:04d}", "page": page, "bbox": bbox(line["bbox"]),
        "text": text, "search_text": search_norm(text), "marked_text": marked_spans(clean),
        "size": round(statistics.median(sizes), 3) if sizes else 0,
        "bold": any(bool(int(s.get("flags") or 0) & 16) or "bold" in str(s.get("font", "")).lower()
                    for s in clean if s.get("text", "").strip()),
        "direction": bbox(line.get("dir", [1, 0])), "spans": clean,
        "role": "body", "table_id": None,
    }


def gaps_1d(intervals: list[tuple[float, float]], low: float, high: float) -> list[tuple[float, float]]:
    intervals = sorted((max(low, a), min(high, b)) for a, b in intervals if b > low and a < high)
    if not intervals:
        return []
    merged: list[list[float]] = []
    for a, b in intervals:
        if merged and a <= merged[-1][1] + .2:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    result = []
    cursor = merged[0][1]
    for a, b in merged[1:]:
        if a > cursor:
            result.append((cursor, a))
        cursor = max(cursor, b)
    return result


def xy_cut(lines: list[dict[str, Any]], page_width: float, depth: int = 0) -> list[list[dict[str, Any]]]:
    """Recursive geometric XY-cut; returns leaves in left-to-right/top-to-bottom order."""
    if len(lines) <= 1 or depth > 16:
        return [lines]
    x0 = min(x["bbox"][0] for x in lines); x1 = max(x["bbox"][2] for x in lines)
    y0 = min(x["bbox"][1] for x in lines); y1 = max(x["bbox"][3] for x in lines)
    if x1-x0 < 2 or y1-y0 < 2:
        return [lines]
    vertical = gaps_1d([(x["bbox"][0], x["bbox"][2]) for x in lines], x0, x1)
    vertical = [g for g in vertical if g[1]-g[0] >= max(8.0, .016 * page_width)]
    if vertical:
        # Prefer a broad internal gutter; do not split at tiny inter-word spaces.
        a, b = max(vertical, key=lambda g: g[1]-g[0])
        cut = (a+b)/2
        left = [x for x in lines if (x["bbox"][0]+x["bbox"][2])/2 < cut]
        right = [x for x in lines if x not in left]
        if left and right:
            return xy_cut(left, page_width, depth+1) + xy_cut(right, page_width, depth+1)
    horizontal = gaps_1d([(x["bbox"][1], x["bbox"][3]) for x in lines], y0, y1)
    if horizontal:
        sizes = [x["size"] for x in lines if x["size"] > 0]
        body = statistics.median(sizes) if sizes else 9.0
        candidates = [g for g in horizontal if g[1]-g[0] >= max(4.0, .55*body)]
        if candidates:
            a, b = max(candidates, key=lambda g: g[1]-g[0])
            cut = (a+b)/2
            top = [x for x in lines if (x["bbox"][1]+x["bbox"][3])/2 < cut]
            bottom = [x for x in lines if x not in top]
            if top and bottom:
                return xy_cut(top, page_width, depth+1) + xy_cut(bottom, page_width, depth+1)
    return [sorted(lines, key=lambda x: (round(x["bbox"][1], 1), x["bbox"][0]))]


def repeated_margin_lines(pages: list[dict[str, Any]]) -> set[str]:
    # Repetition cannot be established from one page. Treating every margin line
    # as repeated on a single-page PDF would remove unique content from full_text.
    if len(pages) < 2:
        return set()
    counts: dict[str, set[int]] = {}
    original: dict[str, str] = {}
    for p in pages:
        h = p["height"]
        for line in p["lines"]:
            y = line["bbox"][1]
            if y > .10*h and line["bbox"][3] < .92*h:
                continue
            key = re.sub(r"\d+", "#", norm(line["text"]).lower())
            key = re.sub(r"\s+", " ", key)
            if len(key) < 3 and not re.fullmatch(r"[#\s]+", key):
                continue
            if re.fullmatch(r"[#\s]+", key):
                digits = re.sub(r"\D", "", line["text"])
                label_digits = re.sub(r"\D", "", str(p.get("label", "")))
                valid_numbers = {str(p["page"])}
                if label_digits:
                    valid_numbers.add(str(int(label_digits)))
                if not digits or str(int(digits)) not in valid_numbers:
                    continue
            counts.setdefault(key, set()).add(p["page"])
            original[key] = line["id"]
    repeated = {k for k, v in counts.items() if len(v) >= min(2, len(pages))}
    result = set()
    for p in pages:
        for line in p["lines"]:
            key = re.sub(r"\d+", "#", norm(line["text"]).lower())
            key = re.sub(r"\s+", " ", key)
            at_margin = line["bbox"][1] <= .10*p["height"] or line["bbox"][3] >= .92*p["height"]
            if re.fullmatch(r"[#\s]+", key):
                digits = re.sub(r"\D", "", line["text"])
                label_digits = re.sub(r"\D", "", str(p.get("label", "")))
                valid_numbers = {str(p["page"])}
                if label_digits:
                    valid_numbers.add(str(int(label_digits)))
                if not digits or str(int(digits)) not in valid_numbers:
                    at_margin = False
            if key in repeated and at_margin:
                line["role"] = "header" if line["bbox"][1] < .12*p["height"] else "footer"
                result.add(line["id"])
    return result


def looks_formula(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    math_count = sum(c in MATH_CHARS for c in stripped)
    greek = any("\u0370" <= c <= "\u03ff" for c in stripped)
    equation_no = bool(re.search(r"\((?:\d+|[A-Z]\d+)\)\s*$", stripped))
    words = re.findall(r"[A-Za-z]{2,}", stripped)
    return bool((math_count and (len(words) <= 18 or equation_no)) or
                (greek and math_count) or (equation_no and len(stripped) < 180))


def mostly_bold(line: dict[str, Any]) -> bool:
    spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
    total = sum(len(s["text"].strip()) for s in spans)
    if not total:
        return bool(line.get("bold"))
    bold = sum(len(s["text"].strip()) for s in spans
               if int(s.get("flags") or 0) & 16 or "bold" in str(s.get("font", "")).lower())
    return bold >= total*.5


def initial_role(line: dict[str, Any], page: dict[str, Any], body_size: float,
                 image_boxes: list[list[float]], in_references: bool = False) -> str:
    text = norm(line["text"])
    if line["role"] in ("header", "footer", "figure_text", "table", "figure_caption", "table_caption"):
        return line["role"]
    if not text:
        return "empty"
    if line.get("table_id"):
        return "table"
    cap = CAPTION_RE.match(text)
    if cap:
        # Body sentences such as "Figure 4a contains ..." and "Table 3: ..."
        # are not captions merely because they begin with a figure/table token.
        separator = bool(re.match(r"^\s*(?:(?:Extended\s+Data\s+)?Fig(?:ure)?\.?|Table)\s*[A-Z]?\d+[A-Za-z]?\s*[.|]", text, re.I))
        if line["bold"] or separator:
            return "table_caption" if cap.group(1).lower().startswith(("table", "supplementary table")) else "figure_caption"
    if any(overlap(line["bbox"], b) > .65 for b in image_boxes):
        return "figure_text"
    if in_references:
        return "reference"
    if re.fullmatch(r"[A-Z]", text):
        return "body"  # drop cap, not a title or section heading
    size = line["size"] or body_size
    numbered = SECTION_RE.match(text)
    heading_bold = mostly_bold(line)
    known = re.match(r"^(?:abstract|summary|introduction|background|methods?|methodology|results?|discussion|conclusions?|references|acknowledg?e?ments?|supplementary\s+material)\b", text, re.I)
    exact_known = bool(re.fullmatch(r"(?:abstract|summary|introduction|background|methods?|methodology|results?|discussion|conclusions?|references|acknowledg?e?ments?|supplementary\s+material)", text, re.I))
    # A prose continuation beginning "methods." is not a section heading.
    # Known multiword headings need heading-like typography; exact labels do not.
    known_heading = bool(known and (exact_known or (len(text) <= 120 and heading_bold and size >= body_size*.98)))
    has_font_metadata = any(s.get("font") for s in line.get("spans", []))
    size_heading = size >= body_size*1.22 and (heading_bold or not has_font_metadata)
    if page["page"] == 1 and line["bbox"][1] < .42*page["height"] and size >= body_size*1.35 and len(text) > 8:
        return "title"
    if len(text) <= 220 and ((numbered and (heading_bold or size >= body_size*1.04)) or known_heading or
                             (heading_bold and size >= body_size*1.04 and not text.endswith(".")) or size_heading):
        return "heading"
    math_count = sum(c in MATH_CHARS for c in text)
    words = re.findall(r"[A-Za-z]{2,}", text)
    if re.search(r"\((?:\d+|[A-Z]\d+)\)\s*$", text) or (math_count >= 2 and len(words) <= 18) or (math_count and len(words) <= 5):
        return "formula"
    if line["bbox"][1] > .78*page["height"] and size < body_size*.88:
        return "footnote"
    return "body"


def reference_number(text: str) -> int | None:
    match = REFERENCE_RE.match(text)
    if not match:
        return None
    return int(match.group(1) or match.group(2))


def paragraphize(lines: list[dict[str, Any]], page: dict[str, Any], body_size: float,
                 image_boxes: list[list[float]],
                 reference_state: dict[str, bool] | None = None) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    in_references = bool(reference_state and reference_state.get("in_references"))

    def flush() -> None:
        nonlocal current
        if not current:
            return
        text = "\n".join(x["text"].strip("\n") for x in current if x["text"].strip())
        if not text.strip():
            current = []
            return
        roles = [x["role"] for x in current if x["role"] != "empty"]
        role = roles[0] if roles else "empty"
        if "table_caption" in roles:
            role = "table_caption"
        elif "figure_caption" in roles:
            role = "figure_caption"
        blocks.append({
            "id": "", "page": page["page"], "bbox": union([x["bbox"] for x in current]),
            "role": role, "text": text, "search_text": search_norm(text),
            "table_id": next((x.get("table_id") for x in current if x.get("table_id")), None),
            "marked_text": "\n".join(x["marked_text"] for x in current),
            "line_ids": [lid for x in current for lid in x.get("source_line_ids", [x["id"]])], "section_path": [],
            "extraction": "ocr" if any(x.get("extraction") == "ocr" for x in current) else "text_layer",
            "reference_number": next((reference_number(x["text"]) for x in current
                                      if x.get("reference_start") or (x["role"] == "reference" and REFERENCE_RE.match(x["text"]))), None),
            "reference_detection": ("numbered_run" if any(x.get("force_reference") for x in current)
                                    else "section_context") if role == "reference" else None,
            "figure_region": next((x.get("figure_region") for x in current if x.get("figure_region")), None),
            "image_bbox": next((x.get("image_bbox") for x in current if x.get("image_bbox")), None),
            "evidence": {"source_id": "", "page": page["page"], "bbox": union([x["bbox"] for x in current])},
        })
        current = []

    for line in lines:
        if line.get("reference_boundary"):
            in_references = False
        if line.get("force_reference"):
            role = "reference"
        elif in_references:
            # A later heading (for example Methods after References) terminates
            # bibliography mode instead of being swallowed as a citation.
            probe = initial_role(line, page, body_size, image_boxes, False)
            if probe in ("heading", "title"):
                in_references = False
                role = probe
            else:
                role = initial_role(line, page, body_size, image_boxes, True)
        else:
            role = initial_role(line, page, body_size, image_boxes, False)
        line["role"] = role
        if role == "heading":
            if re.match(r"^references\b", norm(line["text"]), re.I):
                in_references = True
            else:
                in_references = False
        new = not current
        if current:
            prev = current[-1]
            compatible = role == prev["role"] or {role, prev["role"]} <= {"body", "formula"}
            vertical = line["bbox"][1] - prev["bbox"][3]
            terminal = bool(re.search(r"[.!?:;][\"'”’)\]]*$", prev["text"].strip()))
            indent = line["bbox"][0] - min(x["bbox"][0] for x in current)
            short_prev = prev["bbox"][2] < max(x["bbox"][2] for x in current) - 2.5*body_size
            new = not compatible or vertical > max(5.0, 1.15*body_size)
            if role == "reference" and (line.get("reference_start") or
                                        (not line.get("force_reference") and REFERENCE_RE.match(line["text"]))):
                new = True
            if role in ("body", "formula") and prev["role"] in ("body", "formula") and terminal and (indent > .8*body_size or short_prev):
                new = True
            if role in ("heading", "title") and prev["role"] == role and abs(line["size"]-prev["size"]) > 1.0:
                new = True
            if re.fullmatch(r"[A-Z]", prev["text"].strip()) and role == "body":
                new = False  # keep a drop cap with its paragraph
            if prev["role"] in ("figure_caption", "table_caption") and role == "body" and abs(line["size"]-prev["size"]) < .3:
                line["role"] = prev["role"]
                new = False
        if new:
            flush()
        current.append(line)
    flush()
    if reference_state is not None:
        reference_state["in_references"] = in_references
    return blocks


def _has_bibliographic_evidence(text: str) -> bool:
    return bool(re.search(r"\b(?:18|19|20)\d{2}[a-z]?\b", text, re.I) or
                re.search(r"\b(?:doi|arxiv)\b|https?://", text, re.I))


def mark_unheaded_references(leaf: list[dict[str, Any]], page: dict[str, Any],
                             body_size: float, image_boxes: list[list[float]]) -> None:
    """Mark only strong sequential, bibliography-like numbered runs.

    Some journals omit an explicit ``References`` heading. Four sequential labels
    plus at least three bibliography-like segments is deliberately conservative;
    an arbitrary numbered Methods list is insufficient.
    """
    markers = [(i, reference_number(u["text"])) for i, u in enumerate(leaf)]
    markers = [(i, n) for i, n in markers if n is not None]
    runs: list[list[tuple[int, int]]] = []
    current: list[tuple[int, int]] = []
    for pos, marker in enumerate(markers):
        if current and marker[1] == current[-1][1] + 1 and marker[0]-current[-1][0] <= 30:
            current.append(marker)
            continue
        if current and re.fullmatch(r"\s*(?:\[\d+\]|\d+\.)\s*", leaf[marker[0]]["text"]):
            # A wrapped page range such as "1727." is not a new bibliography
            # label when the actual next sequential label follows immediately.
            expected = current[-1][1]+1
            if any(markers[k][1] == expected for k in range(pos+1, min(len(markers), pos+3))):
                continue
        if current:
            runs.append(current)
        current = [marker]
    if current:
        runs.append(current)
    for run in runs:
        if len(run) < 4:
            continue
        segments = []
        for pos, (start, number) in enumerate(run):
            end = run[pos+1][0] if pos+1 < len(run) else min(len(leaf), start+31)
            segments.append("\n".join(u["text"] for u in leaf[start:end]))
        evidence = sum(_has_bibliographic_evidence(text) for text in segments)
        if evidence < 3 or evidence < math.ceil(len(run)*.5):
            continue
        last_start = run[-1][0]
        tail_end = len(leaf)
        saw_bibliographic_end = False
        for j in range(last_start, len(leaf)):
            unit = leaf[j]
            if j > last_start:
                probe = initial_role(unit, page, body_size, image_boxes, False)
                if probe in ("title", "heading", "header", "footer"):
                    tail_end = j
                    break
                previous = leaf[j-1]
                gap = unit["bbox"][1]-previous["bbox"][3]
                if saw_bibliographic_end and gap > max(4.0, 1.05*body_size):
                    tail_end = j
                    break
            if re.search(r"(?:\(\s*(?:18|19|20)\d{2}[a-z]?\s*\)|\b(?:18|19|20)\d{2}[a-z]?)[.\s]*$",
                         norm(unit["text"]), re.I):
                saw_bibliographic_end = True
        start = run[0][0]
        for j in range(start, tail_end):
            leaf[j]["force_reference"] = True
        for index, number in run:
            if index < tail_end:
                leaf[index]["reference_start"] = True
        if tail_end < len(leaf):
            leaf[tail_end]["reference_boundary"] = True


def table_from_fitz(page: Any, table: Any, page_lines: list[dict[str, Any]], source_id: str,
                    page_no: int, index: int, raw_dict: dict[str, Any] | None = None) -> dict[str, Any]:
    tid = f"t{index:04d}"
    box = bbox(table.bbox)
    raw = table.extract()
    caption = ""
    row_offset = 0
    if raw and raw[0] and isinstance(raw[0][0], str) and re.match(r"^\s*Table\b", raw[0][0], re.I):
        caption = norm(raw[0][0]); row_offset = 1
    # Infer physical column borders from a row that exposes every cell.
    xbounds: list[float] = []
    for row in table.rows:
        cells = [c for c in row.cells if c is not None]
        if len(cells) == table.col_count and cells:
            candidate = [cells[0][0]] + [c[2] for c in cells]
            if all(candidate[i] < candidate[i+1] for i in range(len(candidate)-1)):
                xbounds = candidate
                break
    if not xbounds:
        xbounds = [box[0] + (box[2]-box[0])*j/table.col_count for j in range(table.col_count+1)]

    # Character geometry prevents a cross-column span from being copied into
    # multiple cells. Each character is consumed at most once in logical rows.
    char_spans: list[dict[str, Any]] = []
    # The caller can reuse one page-level rawdict across all detected tables.
    # Standalone/library calls retain the original on-demand behavior.
    if raw_dict is None:
        raw_dict = page.get_text("rawdict")
    for bi, rb in enumerate(raw_dict.get("blocks", [])):
        if rb.get("type") != 0:
            continue
        for li, rl in enumerate(rb.get("lines", [])):
            rspans = rl.get("spans", [])
            sizes = [float(s.get("size") or 0) for s in rspans]
            base = statistics.median(sizes) if sizes else 9.0
            origins = [c.get("origin", [0, 0])[1] for s in rspans if float(s.get("size") or 0) >= .82*base
                       for c in s.get("chars", [])]
            baseline = statistics.median(origins) if origins else 0
            for si, rs in enumerate(rspans):
                char_spans.append({"line_key": (bi, li), "line_bbox": rl["bbox"], "size": float(rs.get("size") or base),
                    "flags": int(rs.get("flags") or 0), "font": rs.get("font", ""), "line_baseline": baseline,
                    "chars": [{"uid": (bi, li, si, ci), **c} for ci, c in enumerate(rs.get("chars", []))]})
    consumed: set[tuple[int, int, int, int]] = set()

    def cell_text(rect: list[float]) -> tuple[str, str]:
        fragments = []
        for sp in char_spans:
            chosen = []
            for c in sp["chars"]:
                cb = c.get("bbox", [0, 0, 0, 0])
                cx, cy = (cb[0]+cb[2])/2, (cb[1]+cb[3])/2
                if c["uid"] not in consumed and rect[0] <= cx < rect[2] and rect[1] <= cy < rect[3]:
                    chosen.append(c)
            if not chosen:
                continue
            consumed.update(c["uid"] for c in chosen)
            fragments.append({"text": "".join(c["c"] for c in chosen), "bbox": union([c["bbox"] for c in chosen]),
                "size": sp["size"], "flags": sp["flags"], "font": sp["font"],
                "origin": chosen[0].get("origin", [0, 0]), "line_baseline": sp["line_baseline"],
                "line_key": sp["line_key"], "line_bbox": sp["line_bbox"]})
        by_line: dict[tuple[int, int], list[dict[str, Any]]] = {}
        for fragment in fragments:
            by_line.setdefault(fragment["line_key"], []).append(fragment)
        raw_lines = []
        marked_lines = []
        for line_parts in by_line.values():
            line_parts.sort(key=lambda s: s["bbox"][0])
            raw_lines.append((min(s["line_bbox"][1] for s in line_parts), min(s["bbox"][0] for s in line_parts),
                              "".join(s["text"] for s in line_parts).strip()))
            marked_lines.append((min(s["line_bbox"][1] for s in line_parts), min(s["bbox"][0] for s in line_parts),
                                 marked_spans(line_parts).strip()))
        raw_lines.sort(); marked_lines.sort()
        return ("\n".join(x[2] for x in raw_lines if x[2]).strip(),
                "\n".join(x[2] for x in marked_lines if x[2]).strip())

    logical = []
    logical_marked = []
    bold_by_row: list[bool] = []
    for ri, row in enumerate(table.rows):
        cells = [c for c in row.cells if c is not None]
        if not cells:
            logical.append([""]*table.col_count); logical_marked.append([""]*table.col_count); bold_by_row.append(False); continue
        # A vertically merged cell can span several logical rows. The shortest
        # cell in this row identifies the current horizontal band; taking the
        # union would consume the following rows' unrelated values.
        anchor = min(cells, key=lambda c: max(1e-6, c[3]-c[1]))
        y0, y1 = anchor[1], anchor[3]
        pairs = [cell_text([xbounds[j], y0, xbounds[j+1], y1]) for j in range(table.col_count)]
        logical.append([x[0] for x in pairs])
        logical_marked.append([x[1] for x in pairs])
        nearby = [l for l in page_lines if l["bbox"][1] < y1 and l["bbox"][3] > y0 and l["bbox"][0] >= box[0]-2 and l["bbox"][2] <= box[2]+2]
        bold_by_row.append(bool(nearby) and sum(l["bold"] for l in nearby) >= len(nearby)/2)
    first_data = len(logical)
    for ri in range(row_offset, len(logical)):
        nonnull = len([c for c in table.rows[ri].cells if c is not None]) if ri < len(table.rows) else 0
        if nonnull >= min(2, table.col_count) and any(v.strip() for v in logical[ri]) and not bold_by_row[ri]:
            first_data = ri
            break
    if first_data == len(logical):
        first_data = min(len(logical), row_offset+1)
    header_logical = logical[row_offset:first_data]
    data_rows = [row for row in logical[first_data:] if any(str(v).strip() for v in row)]
    marked_data_rows = [row for row, raw in zip(logical_marked[first_data:], logical[first_data:]) if any(str(v).strip() for v in raw)]

    # Visual header rows preserve multi-line and multi-tier headers even when the
    # table finder merges them. This is raw geometry, not a guessed col-span.
    header_lines = [l for l in page_lines if l["bbox"][1] >= (table.rows[row_offset].cells[0][1] if row_offset < len(table.rows) and table.rows[row_offset].cells and table.rows[row_offset].cells[0] else box[1])-1 and l["bbox"][3] <= (table.rows[first_data].cells[0][1] if first_data < len(table.rows) and table.rows[first_data].cells and table.rows[first_data].cells[0] else box[3])+1 and l["bbox"][0] >= box[0]-2 and l["bbox"][2] <= box[2]+2]
    visual_headers: list[list[str]] = []
    for ln in sorted(header_lines, key=lambda x: (x["bbox"][1], x["bbox"][0])):
        target = None
        for row in visual_headers:
            if abs(row[0]-ln["bbox"][1]) <= max(2.0, ln["size"]*.35):
                target = row; break
        if target is None:
            target = [ln["bbox"][1]] + [[] for _ in range(table.col_count)]
            visual_headers.append(target)
        center = (ln["bbox"][0]+ln["bbox"][2])/2
        col = min(table.col_count-1, max(0, next((j for j in range(table.col_count) if center <= xbounds[j+1]), table.col_count-1)))
        target[col+1].append(ln["text"].strip())
    visual_clean = [[norm(" ".join(parts)) for parts in row[1:]] for row in visual_headers]
    names = visual_clean[-1] if visual_clean else (header_logical[-1] if header_logical else [f"column_{j+1}" for j in range(table.col_count)])
    for ln in page_lines:
        if overlap(ln["bbox"], box) > .35 and not CAPTION_RE.match(norm(ln["text"])):
            ln["table_id"] = tid
    ambiguous = any(any(row) and any(not x for x in row) for row in visual_clean[:-1]) if visual_clean else bool(header_logical)
    merged_data = any(any(c is None for c in row.cells) for row in table.rows[first_data:])
    review_notes = []
    if ambiguous:
        review_notes.append("Multi-tier header cells are preserved as visual rows; merged-cell spans require visual confirmation.")
    if merged_data:
        review_notes.append("Merged data cells are retained with null geometry in the source table; verify rowspan/colspan before reuse.")
    return {
        "id": tid, "source_id": source_id, "page": page_no, "bbox": box,
        "caption": caption,
        "doi": next((norm(l["text"]) for l in page_lines if re.match(r"^\s*DOI:", l["text"], re.I) and 0 <= l["bbox"][1]-box[3] < 25 and l["bbox"][0] < box[2] and l["bbox"][2] > box[0]), None),
        "header": {"names": names, "visual_rows": visual_clean,
        "logical_rows": header_logical, "col_spans_inferred": False},
        "rows": data_rows, "marked_rows": marked_data_rows,
        "row_count": len(data_rows), "column_count": table.col_count,
        "requires_review": ambiguous or merged_data, "uncertainty": review_notes,
        "source_geometry": {"rows": [[bbox(c) if c is not None else None for c in row.cells] for row in table.rows]}, 
        "evidence": {"source_id": source_id, "page": page_no, "bbox": box},
    }


def layout_units(page: dict[str, Any], tables: list[dict[str, Any]], body_size: float) -> list[dict[str, Any]]:
    """Replace each table and each distinct image region by an atomic unit."""
    units: list[dict[str, Any]] = []
    consumed: set[str] = set()
    page_no = page["page"]
    image_boxes = page.get("image_boxes", [])
    source_lines = [l for l in page["lines"] if not l.get("ocr_superseded")]
    for line in source_lines:
        if any(overlap(line["bbox"], b) > .65 for b in image_boxes):
            line["role"] = "figure_text"
    for tab in tables:
        members = [l for l in source_lines if l.get("table_id") == tab["id"] or
                   (CAPTION_RE.match(norm(l["text"])) and overlap(l["bbox"], tab["bbox"]) > .2) or
                   (re.match(r"^\s*DOI:", l["text"], re.I) and 0 <= l["bbox"][1]-tab["bbox"][3] < 25 and l["bbox"][0] < tab["bbox"][2] and l["bbox"][2] > tab["bbox"][0])]
        if not members:
            continue
        consumed.update(l["id"] for l in members)
        rows = []
        if tab.get("caption"):
            rows.append(tab["caption"])
        rows.extend("\t".join(row) for row in tab["header"].get("visual_rows", []))
        rows.extend("\t".join(row) for row in tab.get("rows", []))
        if tab.get("doi"):
            rows.append(tab["doi"])
        text = "\n".join(rows) or "\n".join(l["text"] for l in members)
        box = union([l["bbox"] for l in members])
        units.append({"id": f"u{page_no:04d}{tab['id']}", "page": page_no, "bbox": box,
            "text": text, "search_text": search_norm(text), "marked_text": text,
            "size": body_size, "bold": False, "direction": [1, 0], "spans": [],
            "role": "table", "table_id": tab["id"], "source_line_ids": [l["id"] for l in members]})

    # Connected image rectangles form one region; disjoint side-by-side figures
    # must not be concatenated into a single page-wide text block.
    parents = list(range(len(image_boxes)))
    def root(i: int) -> int:
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    def intersects(a: list[float], b: list[float]) -> bool:
        return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])
    for i in range(len(image_boxes)):
        for j in range(i):
            if intersects(image_boxes[i], image_boxes[j]):
                ri, rj = root(i), root(j)
                if ri != rj:
                    parents[ri] = rj
    regions: list[list[float]] = []
    region_keys: list[int] = []
    for i, box in enumerate(image_boxes):
        key = root(i)
        if key in region_keys:
            idx = region_keys.index(key)
            regions[idx] = union([regions[idx], box])
        else:
            region_keys.append(key)
            regions.append(box)
    grouped: dict[int, list[dict[str, Any]]] = {}
    unassigned: list[dict[str, Any]] = []
    for line in source_lines:
        if line["role"] != "figure_text" or line["id"] in consumed:
            continue
        candidates = [i for i, region in enumerate(regions) if overlap(line["bbox"], region) > .05]
        if candidates:
            best = max(candidates, key=lambda i: overlap(line["bbox"], regions[i]))
            grouped.setdefault(best, []).append(line)
        else:
            unassigned.append(line)
    groups = [(f"freg{page_no:04d}{i+1:02d}", regions[i], members)
              for i, members in sorted(grouped.items())]
    groups.extend((f"freg{page_no:04d}x{j+1:02d}", line["bbox"], [line])
                  for j, line in enumerate(unassigned))
    for region_id, image_box, figure_lines in groups:
        figure_lines.sort(key=lambda l: (l["bbox"][1], l["bbox"][0]))
        consumed.update(l["id"] for l in figure_lines)
        text = "\n".join(l["text"] for l in figure_lines)
        units.append({"id": f"u{page_no:04d}{region_id}", "page": page_no, "bbox": union([l["bbox"] for l in figure_lines]),
            "text": text, "search_text": search_norm(text), "marked_text": "\n".join(l["marked_text"] for l in figure_lines),
            "size": body_size, "bold": False, "direction": [1, 0], "spans": [], "role": "figure_text",
            "table_id": None, "figure_region": region_id, "image_bbox": image_box,
            "source_line_ids": [l["id"] for l in figure_lines]})
    units.extend(l for l in source_lines if l["id"] not in consumed)
    return units


def reading_order_units(page: dict[str, Any], tables: list[dict[str, Any]], body_size: float) -> list[list[dict[str, Any]]]:
    units = layout_units(page, tables, body_size)
    for unit in units:
        unit["role"] = initial_role(unit, page, body_size, page.get("image_boxes", []))
    # Extend a small-font figure caption across columns only within its own
    # vertical band. Same-size body text elsewhere on the page is not touched.
    for cap in [u for u in units if u["role"] == "figure_caption" and u["size"] < .96*body_size]:
        x0, x1 = cap["bbox"][0], cap["bbox"][2]
        same_column = [u for u in units if abs(u["bbox"][0]-x0) < body_size and
                       u["bbox"][1] >= cap["bbox"][1]-1 and abs(u["size"]-cap["size"]) < .35]
        same_column.sort(key=lambda u: u["bbox"][1])
        y1 = cap["bbox"][3]
        for u in same_column:
            if u["bbox"][1]-y1 > max(4.0, .7*body_size):
                break
            u["role"] = "figure_caption"; y1 = max(y1, u["bbox"][3])
        for u in units:
            if u["bbox"][1] < y1 and u["bbox"][3] > cap["bbox"][1] and abs(u["size"]-cap["size"]) < .35 and u["role"] in ("body", "formula"):
                u["role"] = "figure_caption"
    # A caption in the upper part of a page with images above it commonly
    # terminates a full-width top figure. Keep all labels in that region out of
    # the body narrative, including vector labels absent from image dictionaries.
    top_captions = [u for u in units if u["role"] == "figure_caption" and CAPTION_RE.match(norm(u["text"]))
                    and u["bbox"][1] < .65*page["height"]]
    for cap in top_captions:
        above_images = [b for b in page.get("image_boxes", []) if b[3] <= cap["bbox"][1]+2 and b[1] < .25*page["height"] and
                        b[2] >= cap["bbox"][0] and b[0] <= cap["bbox"][2]]
        has_image_above = bool(above_images)
        figure_x0 = min((b[0] for b in above_images), default=cap["bbox"][0])
        figure_x1 = max((b[2] for b in above_images), default=cap["bbox"][2])
        caption_peers = [u for u in units if u["role"] == "figure_caption" and abs(u["bbox"][1]-cap["bbox"][1]) < 2 and
                         (u is cap or not CAPTION_RE.match(norm(u["text"])))]
        if caption_peers:
            figure_x0 = min(figure_x0, min(u["bbox"][0] for u in caption_peers))
            figure_x1 = max(figure_x1, max(u["bbox"][2] for u in caption_peers))
        # Global top-figure inference is valid only for a genuinely full-width
        # image region; a left-column figure must not consume right-column prose.
        if has_image_above and figure_x1-figure_x0 > .55*page["width"]:
            for u in units:
                center_x = (u["bbox"][0]+u["bbox"][2])/2
                if figure_x0 <= center_x <= figure_x1 and u["bbox"][3] <= cap["bbox"][1]+1 and u["role"] not in ("header", "footer", "title", "figure_caption", "table_caption", "table"):
                    u["role"] = "figure_text"
    special_roles = {"header", "footer", "title", "table", "figure_text", "figure_caption", "table_caption"}
    ordinary = [u for u in units if u["role"] not in special_roles and
                u["bbox"][2]-u["bbox"][0] < .62*page["width"]]
    cuts: list[float] = []
    if len(ordinary) >= 3:
        x0 = min(u["bbox"][0] for u in ordinary); x1 = max(u["bbox"][2] for u in ordinary)
        gutters = [g for g in gaps_1d([(u["bbox"][0], u["bbox"][2]) for u in ordinary], x0, x1)
                   if g[1]-g[0] >= max(8.0, .016*page["width"])]
        cuts = [(a+b)/2 for a, b in gutters]
    prefix = [u for u in units if u["role"] in ("header", "title")]
    suffix = [u for u in units if u["role"] == "footer"]
    middle = [u for u in units if u["role"] not in ("header", "footer", "title")]
    leaves: list[list[dict[str, Any]]] = []
    if prefix:
        leaves.append(prefix)
    if not cuts:
        leaves.extend(xy_cut(middle, page["width"]))
    else:
        bounds = [-math.inf] + cuts + [math.inf]

        def split_band(items: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
            if not items:
                return []
            # Ordinary content crossing a gutter is a horizontal band, not a
            # member of whichever column happens to contain its centre.
            # A geometrically wide float/caption is a horizontal band too.
            # Assigning it to the left column would emit left-column text below
            # the float before right-column text above it.
            crossing = [u for u in items if
                        any(u["bbox"][0] < cut-1 and u["bbox"][2] > cut+1 for cut in cuts)]
            if crossing:
                crossing.sort(key=lambda u: (u["bbox"][1], u["bbox"][0]))
                first = crossing[0]
                band = [first]
                for u in crossing[1:]:
                    prev = band[-1]
                    prev_mid = (prev["bbox"][1]+prev["bbox"][3])/2
                    next_mid = (u["bbox"][1]+u["bbox"][3])/2
                    band_ids = {id(x) for x in band}
                    intervening = [x for x in items if id(x) not in band_ids and id(x) != id(u) and
                                   prev_mid < (x["bbox"][1]+x["bbox"][3])/2 < next_mid]
                    if (not intervening and u["role"] == first["role"] and
                        u["bbox"][1]-prev["bbox"][3] <= max(4.0, 1.15*body_size)):
                        band.append(u)
                    else:
                        break
                band_ids = {id(u) for u in band}
                above = [u for u in items if id(u) not in band_ids and (u["bbox"][1]+u["bbox"][3])/2 < first["bbox"][1]]
                above_ids = {id(u) for u in above}
                rest = [u for u in items if id(u) not in band_ids and id(u) not in above_ids]
                return split_band(above) + [band] + split_band(rest)
            columns: list[list[dict[str, Any]]] = [[] for _ in range(len(bounds)-1)]
            for u in items:
                center = (u["bbox"][0]+u["bbox"][2])/2
                idx = next((j for j in range(len(columns)) if center < bounds[j+1]), len(columns)-1)
                if u["role"] in special_roles:
                    # Floats and captions belong to the column where they start.
                    idx = next((j for j in range(len(columns)) if u["bbox"][0] < bounds[j+1]), len(columns)-1)
                columns[idx].append(u)
            result: list[list[dict[str, Any]]] = []
            for column in columns:
                if column:
                    result.extend(xy_cut(column, page["width"]))
            return result
        leaves.extend(split_band(middle))
    if suffix:
        leaves.append(suffix)
    for leaf in leaves:
        mark_unheaded_references(leaf, page, body_size, page.get("image_boxes", []))
    return leaves


def ocr_page(page: Any, page_no: int, lang: str, dpi: int = 200, timeout_seconds: float = 75) -> list[dict[str, Any]]:
    """OCR one page through Tesseract TSV; raises a clear error if unavailable."""
    zoom = dpi/72
    fitz = import_fitz()
    if fitz is None:
        raise RuntimeError("OCR rendering requires PyMuPDF")
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    try:
        proc = subprocess.run(["tesseract", "stdin", "stdout", "-l", lang, "--psm", "3", "tsv"],
                              input=pix.tobytes("png"), capture_output=True, timeout=max(1, min(75, timeout_seconds)))
    except FileNotFoundError as exc:
        raise RuntimeError("Tesseract executable is unavailable") from exc
    if proc.returncode:
        raise RuntimeError("Tesseract failed: " + proc.stderr.decode("utf-8", "replace")[-400:])
    rows = list(csv.DictReader(io.StringIO(proc.stdout.decode("utf-8", "replace")), delimiter="\t"))
    grouped: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for row in rows:
        text = row.get("text", "")
        if not text.strip():
            continue
        key = tuple(row.get(k, "0") for k in ("block_num", "par_num", "line_num", "page_num"))
        grouped.setdefault(key, []).append(row)
    lines = []
    for group in grouped.values():
        spans = []
        for row in group:
            x0 = float(row["left"])/zoom; y0 = float(row["top"])/zoom
            x1 = x0+float(row["width"])/zoom; y1 = y0+float(row["height"])/zoom
            spans.append({"text": row["text"], "bbox": bbox([x0, y0, x1, y1]),
                "size": round((y1-y0)*.9, 3), "font": "OCR", "flags": 0,
                "origin": [x0, y1], "line_baseline": y1, "confidence": float(row.get("conf", -1))})
        raw_line = {"bbox": union([s["bbox"] for s in spans]), "dir": [1, 0]}
        ln = line_from_spans(spans, raw_line, page_no, len(lines)+1)
        ln["text"] = " ".join(s["text"] for s in spans)
        ln["search_text"] = search_norm(ln["text"]); ln["marked_text"] = ln["text"]
        ln["extraction"] = "ocr"
        ln["confidence"] = round(statistics.mean(s["confidence"] for s in spans), 2)
        lines.append(ln)
    return sorted(lines, key=lambda l: (l["bbox"][1], l["bbox"][0]))


def _ocr_compare_text(text: str) -> str:
    return "".join(c.lower() for c in search_norm(text) if c.isalnum())


def reconcile_ocr_lines(original_lines: list[dict[str, Any]],
                        ocr_lines: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Reconcile OCR with a sparse/garbled text layer without destroying either.

    A geometrically overlapping, similar text-layer line remains authoritative.
    A different OCR line is retained for structure and the overlapping original
    is marked ``ocr_superseded`` so it stays in ``raw_text`` but is not duplicated
    in reading order. Equal text elsewhere on the page is *not* a duplicate:
    repeated headers and repeated scientific phrases must remain possible.
    """
    selected: list[dict[str, Any]] = []
    superseded: set[int] = set()
    for ocr_line in ocr_lines:
        overlapping = [old for old in original_lines
                       if overlap(ocr_line["bbox"], old["bbox"]) > .30 or
                          overlap(old["bbox"], ocr_line["bbox"]) > .30]
        comparable = False
        for old in overlapping:
            a = _ocr_compare_text(ocr_line["text"])
            b = _ocr_compare_text(old["text"])
            similarity = difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0.0
            if similarity >= .80:
                comparable = True
                break
        if comparable:
            continue
        selected.append(ocr_line)
        for old in overlapping:
            superseded.add(id(old))
    for old in original_lines:
        if id(old) in superseded:
            old["ocr_superseded"] = True
    return selected, len(superseded)


def associated_figure_text(caption: dict[str, Any],
                           all_blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Associate a contiguous preceding figure band with a geometric fallback."""
    caption_index = next((i for i, block in enumerate(all_blocks) if block is caption), None)
    if caption_index is not None:
        preceding = []
        for block in reversed(all_blocks[:caption_index]):
            if block["role"] != "figure_text" or block["page"] != caption["page"]:
                break
            preceding.append(block)
        if preceding:
            # This retains every label in a full-width vector figure, not just
            # the closest bottom line. Reading-order bands keep adjacent figures
            # in separate columns/bands.
            return list(reversed(preceding))
    candidates = []
    for block in all_blocks:
        if block["role"] != "figure_text" or block["page"] != caption["page"]:
            continue
        region = block.get("image_bbox") or block["bbox"]
        horizontal = min(region[2], caption["bbox"][2])-max(region[0], caption["bbox"][0])
        gap = caption["bbox"][1]-region[3]
        if horizontal > 0 and gap >= -2:
            candidates.append((gap, block))
    if not candidates:
        return []
    nearest = min(gap for gap, block in candidates)
    return [block for gap, block in candidates if gap <= nearest+12]


def add_cross_page_candidates(doc: dict[str, Any]) -> None:
    """Link conservative cross-page prose candidates without merging raw blocks."""
    links = []
    pages = sorted(doc.get("pages", []), key=lambda p: p["page"])
    blocks_by_page = {p["page"]: [b for b in doc.get("blocks", []) if b["page"] == p["page"]]
                      for p in pages}
    for current, following in zip(pages, pages[1:]):
        if following["page"] != current["page"]+1:
            continue
        previous = [b for b in blocks_by_page[current["page"]] if b["role"] in ("body", "formula")]
        upcoming = [b for b in blocks_by_page[following["page"]] if b["role"] in ("body", "formula")]
        if not previous or not upcoming:
            continue
        left, right = previous[-1], upcoming[0]
        left_text = left["text"].rstrip(); right_text = right["text"].lstrip()
        hyphenated = bool(re.search(r"[A-Za-z]-$", left_text))
        terminal = bool(re.search(r"[.!?:;][\"'”’)\]]*$", left_text))
        lowercase = bool(re.match(r"^[\"'“‘(\[]*[a-z]{2,}\b", right_text))
        if not (hyphenated or (not terminal and lowercase)):
            continue
        left["continues_to_candidate"] = right["id"]
        right["continues_from_candidate"] = left["id"]
        links.append({"relation": "continuation_candidate", "source_id": doc["source_id"],
                      "from_page": left["page"], "from_block_id": left["id"],
                      "to_page": right["page"], "to_block_id": right["id"],
                      "reason": "hyphenated_line_end" if hyphenated else "unterminated_sentence_lowercase_continuation",
                      "note": "Candidate link only; source blocks remain separate and require semantic confirmation."})
    doc["cross_page_links"] = links


def extract_fitz(path: Path, source_id: str, ocr: str = "auto", ocr_lang: str = "eng",
                 max_pages: int | None = None, deadline: float | None = None,
                 checkpoint: Any = None) -> dict[str, Any]:
    fitz = import_fitz()
    if fitz is None:
        raise RuntimeError("PyMuPDF unavailable")
    result: dict[str, Any] = {
        "source_id": source_id, "path": str(path), "sha256": sha256(path),
        "parser": {"name": "paperparse", "version": VERSION, "engine": "pymupdf", "engine_version": getattr(fitz, "VersionBind", getattr(fitz, "__version__", "unknown"))},
        "page_count": 0, "pages": [], "blocks": [], "tables": [], "figures": [], "formulas": [],
        "sections": [], "references": [], "headers_footers": [], "footnotes": [],
        "uncertainty": [], "status": "partial", "full_text": "", "normalized_full_text": "",
    }
    try:
        doc = fitz.open(path)
    except Exception as exc:
        result["uncertainty"].append({"type": "open_failed", "message": str(exc)})
        result["status"] = "failed"
        return result
    if getattr(doc, "needs_pass", False) and not doc.authenticate(""):
        result["uncertainty"].append({"type": "encrypted_pdf", "message": "Password required; no content was guessed."})
        result["status"] = "failed"
        doc.close()
        return result
    page_total = min(len(doc), max_pages or len(doc))
    result["page_count"] = len(doc)
    all_blocks: list[dict[str, Any]] = []
    table_index = 0

    def save_raw_checkpoint() -> None:
        result["full_text"] = "\n\n".join(f"[{source_id} p.{p['page']} page_checkpoint]\n{p.get('combined_text', p['raw_text'])}" for p in result["pages"])
        result["normalized_full_text"] = search_norm(result["full_text"])
        result["status"] = "partial"
        if checkpoint is not None:
            checkpoint(result)

    try:
        for pi in range(page_total):
            if deadline is not None and time.monotonic() >= deadline:
                result["uncertainty"].append({"type": "time_limit", "page": pi+1,
                    "message": "Parsing budget exhausted; previously checkpointed pages are retained."})
                break
            page = doc[pi]
            pno = pi+1
            prec = page.rect
            page_obj: dict[str, Any] = {"page": pno, "label": page.get_label() or str(pno),
                "width": round(prec.width, 3), "height": round(prec.height, 3), "lines": [], "blocks": [],
                "raw_text": page.get_text("text", sort=False), "ocr_applied": False, "ocr_attempted": False, "image_boxes": []}
            raw = page.get_text("dict", sort=False)
            lines: list[dict[str, Any]] = []
            image_boxes: list[list[float]] = []
            for b in raw.get("blocks", []):
                if b.get("type") == 0:
                    for ln in b.get("lines", []):
                        if ln.get("spans"):
                            lines.append(line_from_spans(ln["spans"], ln, pno, len(lines)+1))
                elif b.get("type") == 1:
                    ib = bbox(b.get("bbox", [0, 0, 0, 0]))
                    if (ib[2]-ib[0])*(ib[3]-ib[1]) > .002*prec.width*prec.height:
                        image_boxes.append(ib)
            try:
                for info in page.get_image_info():
                    ib = bbox(info.get("bbox", [0, 0, 0, 0]))
                    if (ib[2]-ib[0])*(ib[3]-ib[1]) > .002*prec.width*prec.height and not any(overlap(ib, old) > .98 and overlap(old, ib) > .98 for old in image_boxes):
                        image_boxes.append(ib)
            except Exception:
                pass
            chars = len(re.sub(r"\s", "", "".join(l["text"] for l in lines)))
            page_area = max(1.0, prec.width*prec.height)
            largest_image = max(((b[2]-b[0])*(b[3]-b[1]) for b in image_boxes), default=0)/page_area
            scan_suspect = chars < 20 or (largest_image > .45 and chars < 800)
            new_ocr = []
            if scan_suspect and ocr == "auto":
                original_lines = lines
                ocr_lines = []
                page_obj["ocr_attempted"] = True
                try:
                    remaining = deadline-time.monotonic() if deadline is not None else 75
                    if remaining < 2:
                        raise TimeoutError("Insufficient parsing budget for OCR")
                    ocr_lines = ocr_page(page, pno, ocr_lang, timeout_seconds=remaining)
                    new_ocr, superseded_count = reconcile_ocr_lines(original_lines, ocr_lines)
                    lines = original_lines + new_ocr
                    page_obj["ocr_applied"] = bool(new_ocr)
                    page_obj["ocr_line_count"] = len(ocr_lines)
                    page_obj["ocr_selected_count"] = len(new_ocr)
                    page_obj["ocr_superseded_count"] = superseded_count
                    if new_ocr:
                        # A scanned body region is not itself a scientific figure.
                        image_boxes = []
                        result["uncertainty"].append({"type": "ocr_text", "page": pno,
                            "ocr_lines": len(new_ocr), "superseded_text_layer_lines": superseded_count,
                            "message": "Limited text layer or large scanned image; selected OCR lines are marked and require visual verification. Superseded source lines remain only in the raw layer and page line audit, not reading order."})
                    elif ocr_lines:
                        page_obj["ocr_note"] = "OCR lines were geometrically and textually redundant with the retained text layer."
                    else:
                        result["uncertainty"].append({"type": "ocr_empty", "page": pno,
                            "message": "OCR returned no text; original text-layer lines were retained."})
                except Exception as exc:
                    lines = original_lines
                    result["uncertainty"].append({"type": "ocr_unavailable", "page": pno, "message": str(exc)})
            elif scan_suspect:
                result["uncertainty"].append({"type": "ocr_required", "page": pno,
                    "message": "A large scanned region has little text-layer coverage; OCR was disabled."})
            for li, ln in enumerate(lines, 1):
                ln["id"] = f"l{pno:04d}{li:04d}"
            if new_ocr:
                page_obj["ocr_text"] = "\n".join(l["text"] for l in new_ocr)
                page_obj["combined_text"] = page_obj["raw_text"] + "\n[OCR selected additions/replacements]\n" + page_obj["ocr_text"]
            if not lines:
                result["uncertainty"].append({"type": "no_usable_text_layer", "page": pno,
                    "message": "No text was recovered; content remains unknown rather than inferred."})
            page_obj["lines"] = lines
            page_obj["image_boxes"] = image_boxes
            if hasattr(page, "find_tables") and lines and not page_obj["ocr_applied"] and (deadline is None or deadline-time.monotonic() > 3):
                try:
                    finder = page.find_tables()
                except Exception as exc:
                    result["uncertainty"].append({"type": "table_detection_failed", "page": pno, "message": str(exc)})
                    finder = None
                if finder is not None:
                    raw_dict_cache: dict[str, Any] | None = None
                    for tab in finder.tables:
                        if deadline is not None and deadline-time.monotonic() <= 2:
                            result["uncertainty"].append({"type": "table_time_limit", "page": pno})
                            break
                        table_index += 1
                        try:
                            if raw_dict_cache is None:
                                raw_dict_cache = page.get_text("rawdict")
                            item = table_from_fitz(page, tab, lines, source_id, pno, table_index,
                                                   raw_dict=raw_dict_cache)
                            result["tables"].append(item)
                        except Exception as exc:
                            result["uncertainty"].append({"type": "table_reconstruction_failed", "page": pno,
                                "table_index": table_index, "message": str(exc)})
            result["pages"].append(page_obj)
            save_raw_checkpoint()
        if len(result["pages"]) < page_total and not any(u.get("type") == "time_limit" for u in result["uncertainty"]):
            result["uncertainty"].append({"type": "time_limit", "message": "Not all pages were reached before the parsing deadline."})
        kept_tables = []
        for tab in result["tables"]:
            page_obj = result["pages"][tab["page"]-1]
            names = tab["header"].get("names", [])
            generic_names = not names or any(not str(x).strip() for x in names) or all(re.fullmatch(r"column_\d+", str(x)) for x in names)
            area = max(0, tab["bbox"][2]-tab["bbox"][0])*max(0, tab["bbox"][3]-tab["bbox"][1])
            in_image = any(overlap(tab["bbox"], ib) > .08 for ib in page_obj.get("image_boxes", []))
            plausible = bool(tab.get("caption")) or (not generic_names and not in_image and area >= 500 and tab["row_count"] >= 1)
            if plausible:
                kept_tables.append(tab)
            else:
                for ln in page_obj["lines"]:
                    if ln.get("table_id") == tab["id"]:
                        ln["table_id"] = None
        result["tables"] = kept_tables
        for tab in kept_tables:
            if tab.get("requires_review"):
                result["uncertainty"].append({"type": "table_review_required", "page": tab["page"], "table_id": tab["id"],
                    "message": "Merged cells or multi-tier headers require visual confirmation before dependent scientific claims are marked complete."})
        repeated_margin_lines(result["pages"])
        # Build reading order once, after repeated margins and table geometry are known.
        # Reference state crosses columns and page boundaries, but later headings reset it.
        reference_state = {"in_references": False}
        for p in result["pages"]:
            body_sizes = [l["size"] for l in p["lines"] if l["size"] > 0 and len(norm(l["text"])) > 20]
            body_size = statistics.median(body_sizes) if body_sizes else 9.0
            page_tables = [t for t in result["tables"] if t["page"] == p["page"]]
            leaves = reading_order_units(p, page_tables, body_size)
            p["blocks"] = []
            page_block_index = 0
            for leaf in leaves:
                for block in paragraphize(leaf, p, body_size, p.get("image_boxes", []), reference_state):
                    page_block_index += 1
                    block["id"] = f"b{p['page']:04d}{page_block_index:04d}"
                    block["evidence"]["source_id"] = source_id
                    p["blocks"].append(block["id"]); all_blocks.append(block)
        # Section paths and global structured collections.
        stack: list[tuple[int, str]] = []
        references_started = False
        for block in all_blocks:
            text = norm(block["text"])
            if block["role"] == "heading":
                m = SECTION_RE.match(text)
                level = m.group(1).count(".")+1 if m else max(1, len(stack))
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, text))
                result["sections"].append({"id": block["id"], "source_id": source_id, "page": block["page"],
                    "title": text, "level": level, "path": [x[1] for x in stack], "bbox": block["bbox"]})
                if re.match(r"^references\b", text, re.I):
                    references_started = True
                elif references_started:
                    references_started = False
            if references_started and block["role"] == "body":
                block["role"] = "reference"
            block["section_path"] = [x[1] for x in stack]
            if block["role"] == "reference":
                result["references"].append(block)
            elif block["role"] == "footnote":
                result["footnotes"].append(block)
            elif block["role"] in ("header", "footer"):
                result["headers_footers"].append(block)
            if block["role"] in ("body", "formula", "footnote"):
                source_lines = [l for l in result["pages"][block["page"]-1]["lines"] if l["id"] in block["line_ids"]]
                for ln in source_lines:
                    if not looks_formula(ln["text"]):
                        continue
                    m = re.search(r"\((\d+|[A-Z]\d+)\)\s*$", norm(ln["text"]))
                    result["formulas"].append({"id": f"eq{len(result['formulas'])+1:04d}", "source_id": source_id,
                        "page": block["page"], "block_id": block["id"], "line_id": ln["id"], "equation_number": m.group(1) if m else None,
                        "raw_text": ln["text"], "marked_text": ln["marked_text"], "bbox": ln["bbox"],
                        "note": "Candidate math line; marked_text uses geometric super/subscript inference, raw_text is authoritative."})
        # Captions are independent records; adjacent caption fragments remain separately traceable.
        for block in all_blocks:
            if block["role"] != "figure_caption":
                continue
            m = CAPTION_RE.match(norm(block["text"]))
            members = associated_figure_text(block, all_blocks)
            member_ids = [b["id"] for b in members]
            image_boxes = [b["image_bbox"] for b in members if b.get("image_bbox")]
            if not m and result["figures"] and result["figures"][-1]["page"] == block["page"]:
                fig = result["figures"][-1]
                fig["caption"] += "\n" + block["text"]
                fig["caption_block_ids"].append(block["id"])
                fig["text_block_ids"] = list(dict.fromkeys(fig["text_block_ids"] + member_ids))
                fig.setdefault("image_bboxes", [])
                for image_box in image_boxes:
                    if image_box not in fig["image_bboxes"]:
                        fig["image_bboxes"].append(image_box)
                fig["bbox"] = union([fig["bbox"], block["bbox"]])
                continue
            result["figures"].append({"id": f"f{len(result['figures'])+1:04d}", "source_id": source_id,
                "label": (m.group(1)+" "+m.group(2)) if m else None, "page": block["page"],
                "caption": block["text"], "caption_block_ids": [block["id"]],
                "text_block_ids": member_ids, "image_bboxes": image_boxes,
                "bbox": block["bbox"], "evidence": block["evidence"]})
        result["blocks"] = all_blocks
        add_cross_page_candidates(result)
        included = [b for b in all_blocks if b["role"] not in ("header", "footer", "figure_text", "empty")]
        result["full_text"] = "\n\n".join(f"[{source_id} p.{b['page']} {b['id']}]\n{b['text']}" for b in included)
        result["normalized_full_text"] = "\n\n".join(b["search_text"] for b in included)
        result["metadata"] = metadata_candidates(result)
        if result["page_count"] > page_total:
            result["uncertainty"].append({"type": "page_limit", "message": f"Extracted {page_total} of {result['page_count']} pages."})
        result["status"] = "failed" if not result["pages"] else ("partial" if result["uncertainty"] else "success")
        result["parser"]["output_stage"] = "structured"
    finally:
        doc.close()
    return result


def metadata_candidates(doc: dict[str, Any]) -> dict[str, Any]:
    if not doc.get("pages"):
        return {}
    p1 = doc["pages"][0]
    blocks = [b for b in doc.get("blocks", []) if b["page"] == 1]
    title = [b for b in blocks if b["role"] == "title"]
    abstract = []
    for i, b in enumerate(blocks):
        if re.match(r"^\s*(?:abstract|summary)\b", b["text"], re.I):
            abstract.append(b)
            for nxt in blocks[i+1:i+3]:
                if nxt["role"] == "body":
                    abstract.append(nxt)
                else:
                    break
            break
    return {
        "title_candidates": [{"text": b["text"], "page": 1, "block_id": b["id"], "bbox": b["bbox"]} for b in title],
        "abstract_candidates": [{"text": b["text"], "page": b["page"], "block_id": b["id"], "bbox": b["bbox"]} for b in abstract],
        "note": "Candidates are geometric/text-pattern matches, not verified bibliographic metadata.",
    }


def extract_poppler(path: Path, source_id: str, max_pages: int | None = None,
                    deadline: float | None = None) -> dict[str, Any]:
    """Dependency-free fallback: words, coordinates, reading order; no table finder."""
    with tempfile.TemporaryDirectory(prefix="paperparse-") as td:
        xml_path = Path(td)/"bbox.xml"
        remaining = deadline-time.monotonic() if deadline is not None else 180
        proc = subprocess.run(["pdftotext", "-bbox-layout", str(path), str(xml_path)], capture_output=True, text=True, timeout=max(1, min(180, remaining)))
        if proc.returncode:
            raise RuntimeError("pdftotext failed: " + proc.stderr[-500:])
        xml_text = xml_path.read_text(encoding="utf-8", errors="replace")
        invalid_xml = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
        sanitized_count = len(invalid_xml.findall(xml_text))
        root = ET.fromstring(invalid_xml.sub("", xml_text).encode("utf-8"))
    pages_xml = [x for x in root.iter() if x.tag.endswith("page")]
    result: dict[str, Any] = {"source_id": source_id, "path": str(path), "sha256": sha256(path),
        "parser": {"name": "paperparse", "version": VERSION, "engine": "poppler-bbox"},
        "page_count": len(pages_xml), "pages": [], "tables": [], "figures": [], "formulas": [],
        "sections": [], "references": [], "headers_footers": [], "footnotes": [], "blocks": [],
        "uncertainty": [{"type": "fallback_limit", "message": "PyMuPDF unavailable; table geometry, image roles and font-based headings are limited."}],
        "status": "partial", "full_text": "", "normalized_full_text": ""}
    if sanitized_count:
        result["uncertainty"].append({"type": "xml_control_chars_sanitized", "count": sanitized_count,
            "message": "Invalid XML control characters in the PDF text layer were replaced with U+FFFD; those glyphs require visual verification."})
    all_blocks = []
    for pi, px in enumerate(pages_xml[:max_pages] if max_pages else pages_xml):
        if deadline is not None and time.monotonic() >= deadline:
            result["uncertainty"].append({"type": "time_limit", "page": pi+1, "message": "Poppler fallback stopped at the shared deadline."})
            break
        pno = pi+1; width = float(px.attrib["width"]); height = float(px.attrib["height"])
        lines = []
        for lx in [x for x in px.iter() if x.tag.endswith("line")]:
            words = ["".join(w.itertext()) for w in list(lx) if w.tag.endswith("word")]
            if not words:
                continue
            text = " ".join(words)
            box = [float(lx.attrib[k]) for k in ("xMin", "yMin", "xMax", "yMax")]
            spans = [{"text": text, "bbox": box, "size": box[3]-box[1], "flags": 0, "font": "", "origin": [box[0], box[3]], "line_baseline": box[3]}]
            lines.append({"id": f"l{pno:04d}{len(lines)+1:04d}", "page": pno, "bbox": bbox(box),
                "text": text, "search_text": search_norm(text), "marked_text": text,
                "size": box[3]-box[1], "bold": False, "direction": [1, 0], "spans": spans,
                "role": "body", "table_id": None})
        p = {"page": pno, "label": str(pno), "width": width, "height": height,
             "lines": lines, "blocks": [], "raw_text": "\n".join(l["text"] for l in lines), "ocr_applied": False}
        result["pages"].append(p)
    repeated_margin_lines(result["pages"])
    reference_state = {"in_references": False}
    for p in result["pages"]:
        sizes = [l["size"] for l in p["lines"] if len(norm(l["text"])) > 20]
        body = statistics.median(sizes) if sizes else 9.0
        for leaf in reading_order_units(p, [], body):
            for block in paragraphize(leaf, p, body, [], reference_state):
                block["id"] = f"b{p['page']:04d}{len(all_blocks)+1:04d}"
                block["evidence"]["source_id"] = source_id
                p["blocks"].append(block["id"]); all_blocks.append(block)
                if block["role"] == "heading":
                    result["sections"].append({"id": block["id"], "source_id": source_id, "page": p["page"],
                        "title": norm(block["text"]), "level": 1, "path": [norm(block["text"])], "bbox": block["bbox"]})
                elif block["role"] == "reference": result["references"].append(block)
                elif block["role"] == "footnote": result["footnotes"].append(block)
                elif block["role"] in ("header", "footer"): result["headers_footers"].append(block)
                elif block["role"] == "figure_caption":
                    result["figures"].append({"id": f"f{len(result['figures'])+1:04d}", "source_id": source_id,
                        "label": None, "page": p["page"], "caption": block["text"], "caption_block_ids": [block["id"]],
                        "bbox": block["bbox"], "evidence": block["evidence"]})
                if block["role"] == "formula":
                    result["formulas"].append({"id": f"eq{len(result['formulas'])+1:04d}", "source_id": source_id,
                        "page": p["page"], "block_id": block["id"], "equation_number": None,
                        "raw_text": block["text"], "marked_text": block["text"], "bbox": block["bbox"]})
    result["blocks"] = all_blocks
    add_cross_page_candidates(result)
    included = [b for b in all_blocks if b["role"] not in ("header", "footer", "figure_text", "empty")]
    result["full_text"] = "\n\n".join(f"[{source_id} p.{b['page']} {b['id']}]\n{b['text']}" for b in included)
    result["normalized_full_text"] = "\n\n".join(b["search_text"] for b in included)
    result["metadata"] = metadata_candidates(result)
    return result


def project(documents: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "documents": documents,
        "pages": [p for d in documents for p in d.get("pages", [])],
        "blocks": [b for d in documents for b in d.get("blocks", [])],
        "sections": [s for d in documents for s in d.get("sections", [])],
        "tables": [t for d in documents for t in d.get("tables", [])],
        "figures": [f for d in documents for f in d.get("figures", [])],
        "formulas": [f for d in documents for f in d.get("formulas", [])],
        "references": [r for d in documents for r in d.get("references", [])],
        "headers_footers": [h for d in documents for h in d.get("headers_footers", [])],
        "footnotes": [f for d in documents for f in d.get("footnotes", [])],
        "cross_page_links": [x for d in documents for x in d.get("cross_page_links", [])],
        "full_text": "\n\n".join(d.get("full_text", "") for d in documents),
        "normalized_full_text": "\n\n".join(d.get("normalized_full_text", "") for d in documents),
    }


def merge_result(case: dict[str, Any], documents: list[dict[str, Any]], work: Path,
                 output: Path, answers: dict[str, Any] | None = None,
                 preserve_old: bool = True) -> dict[str, Any]:
    old = load(output/"result.json", {})
    result = contract_skeleton(case)
    if not isinstance(result, dict): result = {}
    if preserve_old and isinstance(old, dict):
        reserved = AUTO_KEYS | {"case_id", "status", "uncertainty", "change_records", "artifacts", "parser"}
        for key, value in old.items():
            if key not in reserved:
                result[key] = deep_merge(result.get(key), value) if key in result else copy.deepcopy(value)
    result["case_id"] = case.get("case_id", case.get("id", old.get("case_id", "unknown")))
    result["sources"] = [{"source_id": d["source_id"], "path": d.get("path"), "sha256": d.get("sha256"),
                          "page_count": d.get("page_count"), "status": d.get("status")} for d in documents]
    result["status"] = "partial"
    result["uncertainty"] = [{"source_id": d["source_id"], **u} for d in documents for u in d.get("uncertainty", [])]
    if preserve_old and isinstance(old, dict) and isinstance(old.get("uncertainty"), list):
        for item in old["uncertainty"]:
            if item not in result["uncertainty"]:
                result["uncertainty"].append(copy.deepcopy(item))
    result["change_records"] = old.get("change_records", []) if preserve_old and isinstance(old, dict) else []
    result["parser"] = {"name": "paperparse", "version": VERSION}
    values = project(documents)
    # Populate only recognized contract fields, plus the common evidence fields above.
    for key, value in values.items():
        if key in result or key in ("documents", "pages", "blocks", "sections", "tables", "figures", "formulas", "references", "headers_footers", "footnotes", "cross_page_links", "full_text", "normalized_full_text"):
            if key in ("documents", "pages", "blocks", "full_text", "normalized_full_text") or key in result:
                result[key] = value
    if len(documents) == 1 and "document" in result:
        result["document"] = documents[0]
    if "metadata" in result:
        result["metadata"] = documents[0].get("metadata", {}) if len(documents) == 1 else [d.get("metadata", {}) for d in documents]
    result["artifacts"] = {"work_index": str(work/"index.json"), "validation": str(output/"validation.json")}
    result["change_records"].append({"time": now(), "actor": "paperparse", "change": "deterministic_parse", "documents": [d["source_id"] for d in documents]})
    if answers:
        fields = answers.get("fields", answers) if isinstance(answers, dict) else {}
        conflicts = []
        if isinstance(fields, dict):
            for key, value in fields.items():
                if key in {"status", "uncertainty", "change_records", "case_id", "fields"}:
                    continue
                if key in AUTO_KEYS:
                    # Empty tables/pages/etc. are parser-owned too. Their empty
                    # value is not permission for a semantic patch to inject data.
                    if value != result.get(key): conflicts.append(key)
                    continue
                result[key] = deep_merge(result.get(key), value) if key in result else copy.deepcopy(value)
        if isinstance(answers, dict) and answers.get("uncertainty"): 
            extra = answers["uncertainty"]
            result["uncertainty"].extend(extra if isinstance(extra, list) else [extra])
        result["change_records"].append({"time": now(), "actor": "agent_patch", "change": "semantic_fields",
                                          "fields": sorted(fields) if isinstance(fields, dict) else [],
                                          "rejected_automatic_field_overwrites": conflicts})
    result["status"] = answers.get("status", "partial") if isinstance(answers, dict) else "partial"
    if result["status"] not in {"success", "partial", "failed", "unable_to_judge", "refused"}:
        result["status"] = "partial"
        result["uncertainty"].append({"type": "invalid_status", "message": "Unsupported status replaced with partial."})
    return result


def nested_contract_missing(spec: Any, value: Any, path: str) -> list[str]:
    if not isinstance(spec, dict):
        return []
    if isinstance(spec.get("allOf"), list):
        missing = [m for part in spec["allOf"] for m in nested_contract_missing(part, value, path)]
        own = {k: v for k, v in spec.items() if k != "allOf"}
        return missing + nested_contract_missing(own, value, path)
    if spec.get("type") == "object" or "properties" in spec:
        keys = set(spec.get("properties", {})) | {k for k in spec.get("required", []) if isinstance(k, str)}
        if not isinstance(value, dict):
            return [f"{path}.{key}" for key in sorted(keys)]
        missing = []
        for key in sorted(keys):
            if key not in value:
                missing.append(f"{path}.{key}")
            else:
                child = spec.get("properties", {}).get(key)
                missing.extend(nested_contract_missing(child, value[key], f"{path}.{key}"))
        return missing
    if spec.get("type") == "array" and isinstance(value, list) and spec.get("items"):
        return [m for i, item in enumerate(value) for m in nested_contract_missing(spec["items"], item, f"{path}[{i}]")]
    return []


def contract_properties(spec: Any) -> dict[str, Any]:
    if not isinstance(spec, dict):
        return {}
    result: dict[str, Any] = {}
    if isinstance(spec.get("allOf"), list):
        for part in spec["allOf"]:
            result.update(contract_properties(part))
    result.update(spec.get("properties", {}))
    return result


def schema_type_allows(spec: Any, value: Any) -> bool:
    """Validate supplied patch values, including nested properties and array items."""
    if not isinstance(spec, dict):
        return True
    if isinstance(spec.get("allOf"), list) and not all(schema_type_allows(part, value) for part in spec["allOf"]):
        return False
    if isinstance(spec.get("anyOf"), list) and not any(schema_type_allows(part, value) for part in spec["anyOf"]):
        return False
    if isinstance(spec.get("oneOf"), list) and not any(schema_type_allows(part, value) for part in spec["oneOf"]):
        return False
    typ = spec.get("type")
    if typ is None and "properties" in spec:
        typ = "object"
    types = typ if isinstance(typ, list) else ([typ] if typ else [])
    checks = {
        "object": lambda x: isinstance(x, dict), "array": lambda x: isinstance(x, list),
        "string": lambda x: isinstance(x, str),
        "number": lambda x: isinstance(x, (int, float)) and not isinstance(x, bool),
        "integer": lambda x: isinstance(x, int) and not isinstance(x, bool),
        "boolean": lambda x: isinstance(x, bool), "null": lambda x: x is None,
    }
    if types and not any(checks.get(t, lambda x: True)(value) for t in types):
        return False
    if isinstance(value, dict):
        for key, child in value.items():
            if key in spec.get("properties", {}) and not schema_type_allows(spec["properties"][key], value[key]):
                return False
    if isinstance(value, list) and spec.get("items"):
        if not all(schema_type_allows(spec["items"], item) for item in value):
            return False
    return True


def validate_result(result: dict[str, Any], documents: list[dict[str, Any]], case: dict[str, Any]) -> dict[str, Any]:
    expected = set(contract_skeleton(case)) | {"case_id"}
    actual = set(result)
    blocks = {(b.get("evidence", {}).get("source_id"), b["page"], b["id"]): b for d in documents for b in d.get("blocks", [])}
    by_id = {(d["source_id"], b["id"]): b for d in documents for b in d.get("blocks", [])}
    tables_by_id = {(d["source_id"], t["id"]): t for d in documents for t in d.get("tables", [])}
    formulas_by_line = {(d["source_id"], f.get("line_id")): f for d in documents for f in d.get("formulas", []) if f.get("line_id")}
    pages_by_id = {(d["source_id"], p["page"]): p for d in documents for p in d.get("pages", [])}
    lines_by_id = {(d["source_id"], l["id"]): l for d in documents for p in d.get("pages", []) for l in p.get("lines", [])}
    missing = sorted(expected-actual)
    contract = case.get("output_contract", {})
    if isinstance(contract, dict):
        for key, spec in contract_properties(contract).items():
            if key not in AUTO_KEYS and key in result:
                missing.extend(nested_contract_missing(spec, result[key], key))
    findings = [{"type": "missing_contract_field", "field": k} for k in missing]
    evidence_count = 0
    bad_evidence = []

    def check_page(obj: dict[str, Any], expected_page: int, path: str) -> None:
        if "page" not in obj:
            bad_evidence.append({"path": path, "type": "page_missing"})
        elif obj.get("page") != expected_page:
            bad_evidence.append({"path": path, "type": "page_mismatch",
                                 "expected": expected_page, "actual": obj.get("page")})

    def check_bbox(obj: dict[str, Any], path: str, block: dict[str, Any] | None = None) -> None:
        if "bbox" not in obj:
            return
        box = obj.get("bbox")
        if not isinstance(box, (list, tuple)) or len(box) != 4 or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in box):
            bad_evidence.append({"path": path, "type": "invalid_bbox"})
            return
        if box[2] < box[0] or box[3] < box[1]:
            bad_evidence.append({"path": path, "type": "invalid_bbox"})
            return
        page = pages_by_id.get((obj.get("source_id"), obj.get("page")))
        if page and (box[0] < -2 or box[1] < -2 or box[2] > page["width"]+2 or box[3] > page["height"]+2):
            bad_evidence.append({"path": path, "type": "bbox_outside_page"})
        if block and (min(box[2], block["bbox"][2]) <= max(box[0], block["bbox"][0]) or
                      min(box[3], block["bbox"][3]) <= max(box[1], block["bbox"][1])):
            bad_evidence.append({"path": path, "type": "bbox_outside_block"})

    def walk(obj: Any, path: str = "$") -> None:
        nonlocal evidence_count
        if isinstance(obj, dict):
            # Recognize evidence records wherever the original contract places
            # them, including a top-level list. Recursion reaches each once.
            if obj.get("source_id") and obj.get("block_id") and ("quote" in obj or "page" in obj):
                evidence_count += 1
                sid = obj.get("source_id"); bid = obj.get("block_id"); quote = obj.get("quote")
                block = by_id.get((sid, bid))
                if block is None and sid and obj.get("page") and bid:
                    block = blocks.get((sid, obj["page"], bid))
                if block is None:
                    bad_evidence.append({"path": path, "type": "block_not_found"})
                    check_bbox(obj, path)
                else:
                    check_page(obj, block["page"], path)
                    check_bbox(obj, path, block)
                    normalized_quote = search_norm(str(quote)) if quote is not None else ""
                    if not normalized_quote:
                        bad_evidence.append({"path": path, "type": "quote_missing"})
                    elif normalized_quote not in block["search_text"]:
                        bad_evidence.append({"path": path, "type": "quote_not_in_block"})
            if (obj.get("source_id") and obj.get("table_id") and
                    any(k in obj for k in ("row_index", "column_name", "column_index", "quote", "page"))):
                evidence_count += 1
                table = tables_by_id.get((obj.get("source_id"), obj.get("table_id")))
                if table is None:
                    bad_evidence.append({"path": path, "type": "table_not_found"})
                    check_bbox(obj, path)
                else:
                    check_page(obj, table["page"], path)
                    check_bbox(obj, path, table)
                    row_index = obj.get("row_index")
                    row = None
                    if isinstance(row_index, int) and not isinstance(row_index, bool) and 0 <= row_index < len(table.get("rows", [])):
                        row = table["rows"][row_index]
                    else:
                        bad_evidence.append({"path": path, "type": "table_row_not_found", "row_index": row_index})
                    column_index = obj.get("column_index")
                    if column_index is None and "column_name" in obj:
                        matches = [i for i, name in enumerate(table.get("header", {}).get("names", []))
                                   if norm(str(name)) == norm(str(obj.get("column_name")))]
                        if len(matches) == 1:
                            column_index = matches[0]
                        elif len(matches) > 1:
                            bad_evidence.append({"path": path, "type": "ambiguous_table_column"})
                        else:
                            bad_evidence.append({"path": path, "type": "table_column_not_found"})
                    if not isinstance(column_index, int) or isinstance(column_index, bool) or not (0 <= column_index < table.get("column_count", 0)):
                        if not any(f["path"] == path and f["type"] in ("table_column_not_found", "ambiguous_table_column") for f in bad_evidence):
                            bad_evidence.append({"path": path, "type": "table_column_not_found", "column_index": column_index})
                    quote = search_norm(str(obj.get("quote"))) if obj.get("quote") is not None else ""
                    if not quote:
                        bad_evidence.append({"path": path, "type": "quote_missing"})
                    elif row is not None and isinstance(column_index, int) and 0 <= column_index < len(row):
                        if quote not in search_norm(str(row[column_index])):
                            bad_evidence.append({"path": path, "type": "table_cell_quote_mismatch"})
            if obj.get("source_id") and obj.get("line_id") and "quote" in obj:
                evidence_count += 1
                line = lines_by_id.get((obj.get("source_id"), obj.get("line_id")))
                if line is None:
                    bad_evidence.append({"path": path, "type": "formula_line_not_found"})
                else:
                    check_page(obj, line["page"], path)
                    check_bbox(obj, path, line)
                    quote = search_norm(str(obj.get("quote")))
                    if not quote:
                        bad_evidence.append({"path": path, "type": "quote_missing"})
                    elif quote not in line["search_text"]:
                        bad_evidence.append({"path": path, "type": "formula_quote_mismatch"})
                    if "equation_number" in obj:
                        formula = formulas_by_line.get((obj.get("source_id"), obj.get("line_id")))
                        if formula is None or str(formula.get("equation_number")) != str(obj.get("equation_number")):
                            bad_evidence.append({"path": path, "type": "equation_number_mismatch"})
            for k, v in obj.items(): walk(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for i, v in enumerate(obj): walk(v, f"{path}[{i}]")
    # Only semantic answer fields need this check; automatic blocks have evidence objects.
    automatic = set(project(documents)) | AUTO_KEYS
    reserved = {"case_id", "status", "uncertainty", "change_records", "artifacts", "parser"}
    for k, v in result.items():
        if k not in automatic and k not in reserved:
            walk(v, "$."+k)
    for item in bad_evidence:
        findings.append(item)
    semantic_keys = (set(result) | expected) - automatic - reserved
    empty_semantic = sorted(k for k in semantic_keys if k in result and result[k] in (None, "", [], {}))
    for key in empty_semantic:
        findings.append({"type": "empty_semantic_field", "field": key})
    nonempty_semantic = [k for k in semantic_keys if k in result and result[k] not in (None, "", [], {})]
    if nonempty_semantic and evidence_count == 0:
        findings.append({"type": "no_semantic_evidence", "fields": sorted(nonempty_semantic)})
    return {"valid_structure": not missing, "case_id_present": bool(result.get("case_id")),
            "expected_fields": sorted(expected), "missing_fields": sorted(set(missing)),
            "empty_semantic_fields": empty_semantic, "semantic_evidence_checked": evidence_count,
            "evidence_findings": bad_evidence, "findings": findings,
            "note": "Checks field presence and block/table/formula evidence binding; these checks do not prove semantic correctness or completeness."}


def save_all(case: dict[str, Any], documents: list[dict[str, Any]], work: Path, output: Path,
             answers: dict[str, Any] | None = None, preserve_old: bool = True) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True); work.mkdir(parents=True, exist_ok=True)
    result = merge_result(case, documents, work, output, answers, preserve_old)
    dump(output/"result.json", result)
    report = validate_result(result, documents, case)
    if not documents:
        report["findings"].append({"type": "no_documents"})
    elif all(d.get("status") == "failed" or not d.get("pages") for d in documents):
        report["findings"].append({"type": "all_documents_failed"})
        result["status"] = "failed"
    elif any(d.get("status") != "success" for d in documents):
        report["findings"].append({"type": "document_partial"})
        if result.get("status") == "success":
            result["status"] = "partial"
    report["document_statuses"] = {d["source_id"]: d.get("status") for d in documents}
    blocking = [f for f in report["findings"] if f["type"] in
                {"missing_contract_field", "empty_semantic_field", "block_not_found", "quote_not_in_block", "quote_missing",
                 "page_missing", "page_mismatch", "invalid_bbox", "bbox_outside_page", "bbox_outside_block",
                 "table_not_found", "table_row_not_found", "table_column_not_found", "ambiguous_table_column", "table_cell_quote_mismatch",
                 "formula_line_not_found", "formula_quote_mismatch", "equation_number_mismatch",
                 "no_semantic_evidence", "no_documents", "all_documents_failed", "document_partial"}]
    if result.get("status") == "success" and blocking:
        result["status"] = "partial"
        result.setdefault("uncertainty", []).append({"type": "validation_downgrade",
            "message": "Success changed to partial because required semantic fields or evidence checks are incomplete.",
            "finding_types": sorted(set(f["type"] for f in blocking))})
        result.setdefault("change_records", []).append({"time": now(), "actor": "paperparse", "change": "validation_downgrade"})
        report["status_downgraded"] = True
    dump(output/"result.json", result)
    dump(output/"validation.json", report)
    dump(work/"parsed.json", {"documents": documents})
    dump(work/"index.json", {"case_id": result.get("case_id"), "status": result.get("status"),
        "documents": [{"source_id": d["source_id"], "pages": len(d.get("pages", [])),
                       "blocks": len(d.get("blocks", [])), "tables": len(d.get("tables", [])),
                       "figures": len(d.get("figures", [])), "formulas": len(d.get("formulas", []))} for d in documents],
        "validation": {"missing_fields": report["missing_fields"], "evidence_findings": len(report["evidence_findings"])},
        "updated_at": now()})
    return result


def inspect(work: Path, source: str | None, page: int | None, block: str | None,
            table: str | None, query: str | None, max_chars: int) -> dict[str, Any]:
    data = load(work/"parsed.json", {"documents": []})
    docs = [d for d in data["documents"] if not source or d["source_id"] == source]
    out: dict[str, Any] = {"documents": []}
    for d in docs:
        item: dict[str, Any] = {"source_id": d["source_id"]}
        if block:
            item["blocks"] = [b for b in d.get("blocks", []) if b["id"] == block]
        elif table:
            item["tables"] = [t for t in d.get("tables", []) if t["id"] == table]
        elif query:
            try: rx = re.compile(query, re.I)
            except re.error as exc: return {"error": str(exc)}
            item["blocks"] = [b for b in d.get("blocks", []) if rx.search(b["search_text"])]
        else:
            pages = [p for p in d.get("pages", []) if page is None or p["page"] == page]
            item["pages"] = []
            for p in pages:
                ids = set(p["blocks"])
                item["pages"].append({"page": p["page"], "label": p["label"], "width": p["width"], "height": p["height"],
                    "blocks": [b for b in d.get("blocks", []) if b["id"] in ids],
                    "tables": [t for t in d.get("tables", []) if t["page"] == p["page"]]})
        out["documents"].append(item)
    encoded = json.dumps(out, ensure_ascii=False, indent=2)
    if len(encoded) > max_chars:
        return {"truncated": True, "max_chars": max_chars, "text": encoded[:max_chars],
                "hint": "Narrow with --source, --page, --block, --table or --query; do not treat truncation as a complete parse."}
    return out


def render(work: Path, output: Path, source: str, page_no: int, dpi: int) -> dict[str, Any]:
    data = load(work/"parsed.json", {"documents": []})
    doc = next((d for d in data["documents"] if d["source_id"] == source), None)
    if not doc: raise RuntimeError("Unknown source")
    fitz = import_fitz()
    if fitz is None: raise RuntimeError("Rendering requires PyMuPDF")
    path = Path(doc["path"])
    pdf = fitz.open(path)
    try:
        page = pdf[page_no-1]
        target = output/"previews"
        target.mkdir(parents=True, exist_ok=True)
        original = target/f"{source}-p{page_no:04d}-original.png"
        overlay = target/f"{source}-p{page_no:04d}-reading-order.png"
        zoom = dpi/72
        page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).save(original)
        page_blocks = [b for b in doc.get("blocks", []) if b["page"] == page_no]
        colors = {"heading": [0.1, 0.3, 0.9], "figure_caption": [0.7, 0.1, 0.7],
                  "table_caption": [0.8, 0.4, 0], "header": [0.5, 0.5, 0.5], "footer": [0.5, 0.5, 0.5]}
        for order, block in enumerate(page_blocks, 1):
            rect = fitz.Rect(block["bbox"])
            color = colors.get(block["role"], [0.85, 0.1, 0.1] if block["role"] == "body" else [0.1, 0.65, 0.35])
            page.draw_rect(rect, color=color, width=.7)
            page.insert_text((rect.x0, max(7, rect.y0-1)), f"{order}:{block['id']}:{block['role']}", fontsize=5, color=color)
        page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).save(overlay)
        return {"original": str(original), "reading_order": str(overlay), "blocks": len(page_blocks)}
    finally:
        pdf.close()


def cmd_run(args: argparse.Namespace) -> None:
    work = Path(args.work); output = Path(args.output); input_root = Path(args.input_root)
    try:
        case = strict_load(Path(args.case))
    except (OSError, json.JSONDecodeError):
        case = None
    if not isinstance(case, dict):
        work.mkdir(parents=True, exist_ok=True); output.mkdir(parents=True, exist_ok=True)
        dump(output/"result.json", {"case_id": "unknown", "status": "failed", "sources": [],
            "uncertainty": [{"type": "invalid_case", "message": "case.json is missing or is not an object."}],
            "change_records": [{"time": now(), "actor": "paperparse", "change": "failed_early"}]})
        raise SystemExit(2)
    # Write the complete contract skeleton before any expensive parsing.
    save_all(case, [], work, output, preserve_old=False)
    sources = find_pdfs(case, input_root)
    documents: list[dict[str, Any]] = []
    if not sources:
        issue = {"type": "material_missing", "message": "No readable PDF was found in case.json or /input."}
        dump(work/"no-input.json", issue)
        save_all(case, [], work, output, preserve_old=False)
        result = load(output/"result.json", {})
        result["status"] = "failed"
        result.setdefault("uncertainty", []).append(issue)
        result.setdefault("change_records", []).append({"time": now(), "actor": "paperparse", "change": "material_missing"})
        dump(output/"result.json", result)
        report = validate_result(result, [], case)
        report["findings"].append({"type": "no_documents"})
        report["document_statuses"] = {}
        dump(output/"validation.json", report)
        return
    deadline = time.monotonic() + args.budget_seconds
    latest: dict[str, dict[str, Any]] = {}
    for src in sources:
        path = Path(src["path"]); sid = src["source_id"]

        def checkpoint(partial: dict[str, Any], sid: str = sid) -> None:
            latest[sid] = partial
            save_all(case, documents + [partial], work, output, preserve_old=False)

        try:
            if deadline-time.monotonic() <= 1:
                raise TimeoutError("Global parsing budget exhausted before opening this source")
            if import_fitz() is not None:
                doc = extract_fitz(path, sid, args.ocr, args.ocr_lang, args.max_pages, deadline, checkpoint)
            else:
                doc = extract_poppler(path, sid, args.max_pages, deadline)
        except Exception as exc:
            doc = latest.get(sid)
            if doc is not None and doc.get("pages"):
                doc["status"] = "partial"
                issue_type = "time_limit" if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)) else "parse_interrupted"
                doc.setdefault("uncertainty", []).append({"type": issue_type, "message": str(exc)})
            else:
                issue_type = "time_limit" if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)) else "parse_failed"
                doc = {"source_id": sid, "path": str(path), "status": "failed", "pages": [],
                       "blocks": [], "tables": [], "figures": [], "formulas": [], "sections": [], "references": [],
                       "headers_footers": [], "footnotes": [], "uncertainty": [{"type": issue_type, "message": str(exc)}],
                       "full_text": "", "normalized_full_text": ""}
        documents.append(doc)
        # Incremental durable save after each source and every raw-page checkpoint.
        save_all(case, documents, work, output, preserve_old=False)
    print(json.dumps(load(work/"index.json", {}), ensure_ascii=False, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Initialize result.json early and parse all actual input PDFs")
    run.add_argument("--case", default="/input/case.json"); run.add_argument("--task", default="/input/task.md")
    run.add_argument("--input-root", default="/input"); run.add_argument("--work", default="/app/work")
    run.add_argument("--output", default="/app/output"); run.add_argument("--ocr", choices=["auto", "never"], default="auto")
    run.add_argument("--ocr-lang", default=os.environ.get("PDF_PARSE_OCR_LANG", "eng")); run.add_argument("--max-pages", type=int)
    run.add_argument("--budget-seconds", type=float, default=300, help="Shared parser deadline; reserve the remaining harness time for answers")
    ins = sub.add_parser("inspect", help="Read a bounded evidence slice")
    ins.add_argument("--work", default="/app/work"); ins.add_argument("--source"); ins.add_argument("--page", type=int)
    ins.add_argument("--block"); ins.add_argument("--table"); ins.add_argument("--query"); ins.add_argument("--max-chars", type=int, default=12000)
    fin = sub.add_parser("finalize", help="Merge an Agent semantic patch without overwriting deterministic fields")
    fin.add_argument("--case", default="/input/case.json"); fin.add_argument("--work", default="/app/work")
    fin.add_argument("--output", default="/app/output"); fin.add_argument("--answers", default="/app/work/answers.json")
    ren = sub.add_parser("render", help="Render original and numbered reading-order overlay for one page")
    ren.add_argument("--work", default="/app/work"); ren.add_argument("--output", default="/app/output")
    ren.add_argument("--source", required=True); ren.add_argument("--page", type=int, required=True); ren.add_argument("--dpi", type=int, default=130)
    args = ap.parse_args()
    if args.command == "run":
        cmd_run(args)
    elif args.command == "inspect":
        print(json.dumps(inspect(Path(args.work), args.source, args.page, args.block, args.table, args.query, args.max_chars), ensure_ascii=False, indent=2))
    elif args.command == "finalize":
        try:
            case = strict_load(Path(args.case))
            data = strict_load(Path(args.work)/"parsed.json")
            answers = strict_load(Path(args.answers))
            if not isinstance(case, dict) or not isinstance(data, dict) or not isinstance(answers, dict):
                raise ValueError("case, parsed data and answers must be JSON objects")
            if "fields" in answers and not isinstance(answers["fields"], dict):
                raise ValueError("answers.fields must be a JSON object")
            fields = answers.get("fields", {})
            properties = contract_properties(case.get("output_contract", {}))
            for key, value in fields.items():
                if key in properties and not schema_type_allows(properties[key], value):
                    raise ValueError(f"answers.fields.{key} does not match the output_contract type")
            if "uncertainty" in answers and not isinstance(answers["uncertainty"], (list, dict, str)):
                raise ValueError("answers.uncertainty must be a list, object or string")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            print(json.dumps({"error": "invalid_finalize_input", "message": str(exc),
                              "result_unchanged": True}, ensure_ascii=False), file=sys.stderr)
            raise SystemExit(2)
        result = save_all(case, data.get("documents", []), Path(args.work), Path(args.output), answers, preserve_old=True)
        print(json.dumps({"status": result.get("status"), "validation": load(Path(args.output)/"validation.json", {})}, ensure_ascii=False, indent=2))
    elif args.command == "render":
        print(json.dumps(render(Path(args.work), Path(args.output), args.source, args.page, args.dpi), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
