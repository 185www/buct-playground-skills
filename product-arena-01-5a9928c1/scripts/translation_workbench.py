#!/usr/bin/env python3
"""Evidence-aligned scientific translation workbench.

Standard-library XML workflow; PDF extraction uses pdftotext and, when available,
pdftoppm + tesseract. The Agent translates small batches; this program owns all
stable identifiers, source locators, coverage accounting, and output assembly.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

TOKEN_RE = re.compile(r"\[\[T(\d{3,})\]\]")
NUMBER_RE = re.compile(r"[-+−]?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:[eE][-+−]?\d+)?%?")
CITATION_RE = re.compile(r"\[(?:\d+|[A-Za-z]+\d+)(?:\s*[-–—,;]\s*(?:\d+|[A-Za-z]+\d+))*\]")
BLOCK_TAGS = {
    "article-title", "subtitle", "title", "label", "p", "td", "th", "kwd",
    "disp-formula", "abstract", "caption", "ref", "mixed-citation",
    "element-citation",
}
ATOMIC_TAGS = {"inline-formula", "sub", "sup", "tex-math", "math"}
NEG_SOURCE_RE = re.compile(
    r"\b(?:not|no|none|neither|nor|without|lack(?:s|ed|ing)?|absen(?:t|ce)|"
    r"cannot|couldn't|didn't|doesn't|don't|never|rather\s+than|fewer|less)\b",
    re.I,
)
NEG_TARGET_RE = re.compile(r"不|无|未|没|非|否|缺乏|缺少|不能|从未|绝不|而非|少于|低于|小于|较少|更少|较低|更低")
CJK_RE = re.compile(r"[\u3400-\u9fff]")
UNIT_RE = re.compile(r"\d\s*(degrees?\s+Celsius|degrees?\s+C|deg\.?\s*C|°\s*C|℃|degrees?\s+Fahrenheit|degrees?\s+F|deg\.?\s*F|°\s*F|℉|kg|mg|µg|μg|ug|mL|µL|μL|uL|nM|mM|µM|μM|uM|pM|mmol|µmol|μmol|mol|kPa|MPa|Pa|kHz|MHz|GHz|Hz|ms|µs|μs|ns|min|kV|mV|kW|mA|kJ|nm|µm|μm|um|mm|cm|m|g|L|h|s|V|A|W|J|K)(?![A-Za-z])")
RELATION_CHECKS = [
    ("causal_relation_review", re.compile(r"\b(?:because|therefore|thus|hence|due\s+to|caused?\s+by|leads?\s+to|results?\s+in)\b", re.I), re.compile(r"因为|因此|由于|导致|使得|故|所以|引起|造成|从而")),
    ("concessive_relation_review", re.compile(r"\b(?:although|though|however|but|whereas|despite|in\s+spite\s+of)\b", re.I), re.compile(r"尽管|虽然|但是|但|然而|而|即使|反之")),
    ("hedging_review", re.compile(r"\b(?:may|might|could|suggests?|approximately|about|around|potential(?:ly)?|possibly|likely)\b", re.I), re.compile(r"可能|可|约|大约|提示|潜在|大概|左右|有望|倾向于")),
]
ABBREVIATIONS = {
    "e.g.", "i.e.", "etc.", "et al.", "fig.", "figs.", "eq.", "eqs.",
    "dr.", "prof.", "mr.", "mrs.", "ms.", "vs.", "cf.", "ca.", "no.",
    "ref.", "refs.", "sec.", "al.", "inc.", "ltd.", "u.s.", "u.k.",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def local(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].lower()


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def atomic_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def plain_from_markup(text: str) -> str:
    try:
        root = ET.fromstring("<wrapper>" + text + "</wrapper>")
        return normalize_space("".join(root.itertext()))
    except ET.ParseError:
        return normalize_space(re.sub(r"<[^>]+>", "", text))


def qname(tag: str) -> str:
    return local(tag)


def node_xml(element: ET.Element, include_tail: bool = False) -> str:
    """Serialize normalized JATS-like XML while retaining inline structure."""
    name = qname(element.tag)
    attributes = "".join(
        f" {qname(str(key))}={quoteattr(str(value))}" for key, value in element.attrib.items()
    )
    content = escape(element.text or "")
    content += "".join(node_xml(child, include_tail=True) for child in list(element))
    if content or list(element):
        rendered = f"<{name}{attributes}>{content}</{name}>"
    else:
        rendered = f"<{name}{attributes}/>"
    if include_tail:
        rendered += escape(element.tail or "")
    return rendered


def inner_xml(element: ET.Element) -> str:
    return escape(element.text or "") + "".join(
        node_xml(child, include_tail=True) for child in list(element)
    )


def protect_inline(element: ET.Element) -> tuple[str, dict[str, str]]:
    tokens: dict[str, str] = {}

    def token(value: str) -> str:
        key = f"[[T{len(tokens):03d}]]"
        tokens[key] = value
        return key

    def visit(node: ET.Element, root: bool = False) -> str:
        name = local(node.tag)
        if not root and name in ATOMIC_TAGS:
            return token(node_xml(node)) + escape(node.tail or "")
        if root:
            start = escape(node.text or "")
        else:
            attributes = "".join(
                f" {qname(str(key))}={quoteattr(str(value))}" for key, value in node.attrib.items()
            )
            start = token(f"<{name}{attributes}>") + escape(node.text or "")
        start += "".join(visit(child) for child in list(node))
        if not root:
            start += token(f"</{name}>")
        if not root:
            start += escape(node.tail or "")
        return start

    return normalize_space(visit(element, root=True)), tokens


def restore_tokens(text: str, tokens: dict[str, str]) -> str:
    def replacement(match: re.Match[str]) -> str:
        key = match.group(0)
        if key not in tokens:
            raise ValueError(f"unknown protected token {key}")
        return tokens[key]
    return TOKEN_RE.sub(replacement, text)


def markup_token_kind(value: str) -> tuple[str, str]:
    end = re.fullmatch(r"</\s*([A-Za-z_][\w:.-]*)\s*>", value)
    if end:
        return "end", end.group(1)
    start = re.fullmatch(r"<([A-Za-z_][\w:.-]*)(?:\s+[^<>]*)?>", value)
    if start and not value.endswith("/>"):
        return "start", start.group(1)
    return "atomic", ""


def scan_markup_stack(text: str, tokens: dict[str, str], initial: list[str] | None = None) -> list[str]:
    stack = list(initial or [])
    for match in TOKEN_RE.finditer(text):
        key = match.group(0)
        if key not in tokens:
            raise ValueError(f"unknown protected token {key}")
        kind, tag = markup_token_kind(tokens[key])
        if kind == "start":
            stack.append(key)
        elif kind == "end":
            if not stack:
                raise ValueError(f"closing token {key} has no open {tag} context")
            open_key = stack[-1]
            _, open_tag = markup_token_kind(tokens[open_key])
            if open_tag != tag:
                raise ValueError(f"crossed or mismatched markup: {open_tag} is closed by {tag}")
            stack.pop()
    return stack


def validate_translation_markup(sentence: dict[str, Any], paragraph: dict[str, Any], target: str) -> str:
    tokens = paragraph["tokens"]
    pieces = split_sentences(paragraph["translation_input"])
    index = sentence["sentence_index"] - 1
    if index < 0 or index >= len(pieces):
        raise ValueError("sentence index is inconsistent with its source paragraph")
    before = " ".join(pieces[:index])
    initial_stack = scan_markup_stack(before, tokens)
    source_final_stack = scan_markup_stack(pieces[index], tokens, initial_stack)
    target_final_stack = scan_markup_stack(target, tokens, initial_stack)
    if target_final_stack != source_final_stack:
        raise ValueError("translation changes cross-sentence markup context")
    if re.search(r"[<>]", TOKEN_RE.sub("", target)):
        raise ValueError("raw < or > markup was added outside protected tokens; use XML entities for literal symbols")
    restored = restore_tokens(target, tokens)
    prefix = "".join(tokens[key] for key in initial_stack)
    suffix = "".join(f"</{markup_token_kind(tokens[key])[1]}>" for key in reversed(target_final_stack))
    try:
        ET.fromstring("<wrapper>" + prefix + restored + suffix + "</wrapper>")
    except ET.ParseError as exc:
        raise ValueError(f"restored translation is not well-formed inline XML: {exc}") from exc
    return restored


def split_sentences(text: str) -> list[str]:
    """Conservative scientific sentence splitter; protected markup stays atomic."""
    if not text.strip():
        return []
    boundaries: list[int] = []
    for index, char in enumerate(text):
        if char not in ".!?":
            continue
        if char == ".":
            if index > 0 and index + 1 < len(text) and text[index - 1].isdigit() and text[index + 1].isdigit():
                continue
            prefix = text[: index + 1]
            word_match = re.search(r"((?:[A-Za-z]\.){2,}|[A-Za-z]+(?:\s+[A-Za-z]+)?\.)$", prefix)
            if word_match and word_match.group(1).lower() in ABBREVIATIONS:
                continue
            if re.search(r"(?:^|\s)[A-Z]\.$", prefix):
                before_initial = prefix[:-2].rstrip()
                previous_word = re.search(r"([A-Za-z]+)$", before_initial)
                if previous_word is None or previous_word.group(1)[0].isupper():
                    continue
        cursor = index + 1
        while cursor < len(text) and text[cursor] in "'\")]}”’":
            cursor += 1
        if cursor >= len(text) or not text[cursor].isspace():
            continue
        while cursor < len(text) and text[cursor].isspace():
            cursor += 1
        if cursor < len(text):
            following = text[cursor:]
            if re.match(r"^(?:\[\[T\d{3,}\]\])*[a-z]", following):
                continue
        boundaries.append(cursor)
    pieces: list[str] = []
    start = 0
    for end in boundaries:
        piece = text[start:end].strip()
        if piece:
            pieces.append(piece)
        start = end
    final = text[start:].strip()
    if final:
        pieces.append(final)
    return pieces or [text.strip()]


def sentence_source_text(tokenized: str, tokens: dict[str, str]) -> str:
    restored = restore_tokens(tokenized, tokens)
    return plain_from_markup(restored)


def parent_map(root: ET.Element) -> dict[ET.Element, ET.Element]:
    return {child: parent for parent in root.iter() for child in list(parent)}


def element_path(element: ET.Element, root: ET.Element, parents: dict[ET.Element, ET.Element]) -> str:
    parts: list[str] = []
    current: ET.Element | None = element
    while current is not None and current is not root:
        parent = parents.get(current)
        if parent is None:
            break
        same_tag = [child for child in list(parent) if local(child.tag) == local(current.tag)]
        index = same_tag.index(current) + 1
        parts.append(f"{local(current.tag)}[{index}]")
        current = parent
    return "/".join(reversed(parts)) or f"{local(root.tag)}[1]"


def ancestor_chain(element: ET.Element, root: ET.Element, parents: dict[ET.Element, ET.Element]) -> list[ET.Element]:
    chain: list[ET.Element] = []
    current = parents.get(element)
    while current is not None:
        chain.append(current)
        if current is root:
            break
        current = parents.get(current)
    return chain


def direct_child_text(element: ET.Element, tag: str) -> str:
    for child in list(element):
        if local(child.tag) == tag:
            return normalize_space("".join(child.itertext()))
    return ""


def is_base_block(element: ET.Element, parents: dict[ET.Element, ET.Element]) -> bool:
    name = local(element.tag)
    if name not in BLOCK_TAGS:
        return False
    if name in {"td", "th", "caption", "abstract", "ref"}:
        if any(local(desc.tag) == "p" for desc in element.iter() if desc is not element):
            return False
    if name in {"mixed-citation", "element-citation"}:
        parent = parents.get(element)
        if parent is not None and local(parent.tag) == "ref":
            return False
    if name == "disp-formula":
        parent = parents.get(element)
        if parent is not None and local(parent.tag) == "p":
            return False
    return True


def is_candidate_block(element: ET.Element, parents: dict[ET.Element, ET.Element]) -> bool:
    if not is_base_block(element, parents):
        return False
    ancestor = parents.get(element)
    while ancestor is not None:
        if is_base_block(ancestor, parents):
            return False  # the nearest outer block already carries this text exactly once
        ancestor = parents.get(ancestor)
    return True


def block_kind(element: ET.Element, ancestors: list[ET.Element]) -> str:
    name = local(element.tag)
    tags = {local(item.tag) for item in ancestors}
    if "supplementary-material" in tags or name == "supplementary-material":
        prefix = "supplementary"
    elif "fig" in tags:
        prefix = "figure"
    elif "table-wrap" in tags:
        prefix = "table"
    elif "ref-list" in tags or name == "ref":
        prefix = "reference"
    elif "abstract" in tags or name == "abstract":
        prefix = "abstract"
    else:
        prefix = "body"
    if name == "label":
        return prefix + "_label"
    if name in {"title", "article-title", "subtitle"}:
        return prefix + "_title" if prefix != "body" else "section_title"
    if any(local(item.tag) == "caption" for item in ancestors):
        return prefix + "_caption"
    if name in {"td", "th"}:
        return "table_header" if name == "th" else "table_cell"
    if name == "disp-formula":
        return "formula"
    if prefix == "reference":
        return "reference"
    return prefix + "_paragraph"


def section_context(ancestors: list[ET.Element]) -> str:
    for ancestor in ancestors:
        if local(ancestor.tag) == "sec":
            title = direct_child_text(ancestor, "title")
            if title:
                return title
    return ""


def selected_by_scope(record: dict[str, Any], selectors: list[str], source_type: str) -> bool:
    if not selectors or selectors == ["main"]:
        if source_type == "pdf":
            return True
        tags = set(record["ancestor_tags"])
        if "ref-list" in tags or record["kind"] == "reference":
            return False
        if "body" in tags or "abstract" in tags or "back" in tags or "floats-group" in tags:
            return True
        return record["kind"] in {"body_title", "abstract_title", "abstract_paragraph"} or record["tag"] in {"article-title", "subtitle", "kwd"}
    for selector in selectors:
        if selector == "all":
            return True
        if selector == "main":
            return selected_by_scope(record, [], source_type)
        if selector in {"references", "refs"}:
            if "ref-list" in record["ancestor_tags"] or record["kind"] == "reference":
                return True
        elif selector in {"supplementary", "supp"}:
            if "supplementary-material" in record["ancestor_tags"]:
                return True
        elif selector.startswith("id:") and selector[3:] in record["container_ids"]:
            return True
        elif selector.startswith("path:"):
            wanted = selector[5:].strip("/")
            path = record["source_path"].strip("/")
            if path == wanted or path.startswith(wanted + "/"):
                return True
        elif selector.startswith("kind:") and record["kind"] == selector[5:]:
            return True
        elif selector.startswith("tag:") and record["tag"] == selector[4:]:
            return True
        elif selector.startswith("section:") and record["section"].casefold() == selector[8:].casefold():
            return True
        elif selector.startswith("page:") and source_type == "pdf":
            wanted_pages = parse_pages(selector[5:])
            if wanted_pages.intersection(record.get("pages") or []):
                return True
    return False


def parse_pages(specification: str) -> set[int]:
    pages: set[int] = set()
    for part in specification.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            first, last = part.split("-", 1)
            pages.update(range(int(first), int(last) + 1))
        else:
            pages.add(int(part))
    return pages


def xml_graphic_diagnostics(root: ET.Element, selectors: list[str]) -> tuple[list[str], list[str]]:
    parents = parent_map(root)
    warnings: list[str] = []
    errors: list[str] = []
    for element in root.iter():
        if local(element.tag) not in {"graphic", "inline-graphic", "media"}:
            continue
        ancestors = ancestor_chain(element, root, parents)
        path = element_path(element, root, parents)
        record = {
            "source_path": path, "tag": local(element.tag), "kind": "graphic",
            "section": section_context(ancestors),
            "container_ids": [item.attrib["id"] for item in [element] + ancestors if "id" in item.attrib],
            "ancestor_tags": [local(item.tag) for item in ancestors], "pages": [],
        }
        if not selected_by_scope(record, selectors, "xml"):
            continue
        href = next((str(value) for key, value in element.attrib.items() if local(key) == "href"), "")
        locator = path + (f" ({href})" if href else "")
        table = next((item for item in ancestors if local(item.tag) == "table-wrap"), None)
        formula = next((item for item in ancestors if local(item.tag) in {"disp-formula", "inline-formula"}), None)
        textual_table = table is not None and any(
            normalize_space("".join(desc.itertext()))
            for desc in table.iter() if local(desc.tag) in {"td", "th"}
        )
        textual_math = formula is not None and any(
            normalize_space("".join(desc.itertext()))
            for desc in formula.iter() if local(desc.tag) in {"math", "tex-math"}
        )
        if table is not None and not textual_table:
            errors.append(f"graphic-only table has no nonempty textual cell alternative at {locator}; table content requires visual/manual extraction")
        elif formula is not None and not textual_math:
            formula_text = normalize_space("".join(formula.itertext()))
            label_text = " ".join(direct_child_text(formula, "label").split())
            meaningful = normalize_space(formula_text.replace(label_text, "", 1)) if label_text else formula_text
            if not meaningful:
                errors.append(f"graphic-only formula has no nonempty textual/MathML alternative at {locator}; symbols require visual/manual extraction")
            else:
                warnings.append(f"formula also has a graphic alternative at {locator}; verify equivalence when relevant")
        else:
            warnings.append(f"image content is outside the text inventory at {locator}; inspect only if the task requests image-embedded text")
    return warnings, errors


def extract_xml(source: Path, selectors: list[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    try:
        tree = ET.parse(source)
    except (ET.ParseError, OSError) as exc:
        raise ValueError(f"XML parsing failed for {source}: {exc}") from exc
    root = tree.getroot()
    parents = parent_map(root)
    candidates = [element for element in root.iter() if is_candidate_block(element, parents)]
    inventory: list[dict[str, Any]] = []
    selected_records: list[dict[str, Any]] = []
    sentences: list[dict[str, Any]] = []
    for number, element in enumerate(candidates, 1):
        paragraph_id = f"P{number:05d}"
        ancestors = ancestor_chain(element, root, parents)
        ancestor_tags = [local(item.tag) for item in ancestors]
        container_ids = [item.attrib["id"] for item in [element] + ancestors if "id" in item.attrib]
        record: dict[str, Any] = {
            "paragraph_id": paragraph_id,
            "source_path": element_path(element, root, parents),
            "tag": local(element.tag),
            "kind": block_kind(element, ancestors),
            "section": section_context(ancestors),
            "container_ids": container_ids,
            "ancestor_tags": ancestor_tags,
            "page": None,
            "pages": [],
        }
        record["selected"] = selected_by_scope(record, selectors, "xml")
        inventory.append({key: value for key, value in record.items() if key != "ancestor_tags"})
        if not record["selected"]:
            continue
        source_markup = inner_xml(element).strip()
        tokenized, tokens = protect_inline(element)
        source_text = normalize_space("".join(element.itertext()))
        full_record = {key: value for key, value in record.items() if key not in {"ancestor_tags", "selected"}}
        full_record.update({
            "source": source_markup,
            "source_text": source_text,
            "translation_input": tokenized,
            "tokens": tokens,
            "source_sha256": hashlib.sha256(source_markup.encode("utf-8")).hexdigest(),
        })
        selected_records.append(full_record)
        pieces = split_sentences(tokenized)
        for sentence_number, piece in enumerate(pieces, 1):
            sentence_id = f"{paragraph_id}.S{sentence_number:03d}"
            sentence_tokens = sorted(set(TOKEN_RE.findall(piece)))
            token_keys = [f"[[T{token_number}]]" for token_number in sentence_tokens]
            sentences.append({
                "sentence_id": sentence_id,
                "paragraph_id": paragraph_id,
                "sentence_index": sentence_number,
                "source_path": record["source_path"],
                "kind": record["kind"],
                "section": record["section"],
                "page": None,
                "pages": [],
                "source": restore_tokens(piece, tokens),
                "source_text": sentence_source_text(piece, tokens),
                "translation_input": piece,
                "token_keys": token_keys,
            })
    graphic_warnings, graphic_errors = xml_graphic_diagnostics(root, selectors)
    info = {
        "path": str(source),
        "type": "xml",
        "sha256": sha256(source),
        "inventory_blocks": len(inventory),
        "selected_blocks": len(selected_records),
        "selected_sentences": len(sentences),
        "extraction_warnings": graphic_warnings,
        "extraction_errors": graphic_errors,
    }
    return inventory, selected_records, sentences, info


def pdf_text_with_pdftotext(source: Path) -> tuple[str, list[str]]:
    executable = shutil.which("pdftotext")
    if not executable:
        return "", ["pdftotext is unavailable"]
    try:
        process = subprocess.run(
            [executable, "-enc", "UTF-8", str(source), "-"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=60,
        )
    except subprocess.TimeoutExpired:
        return "", ["pdftotext exceeded the 60-second timeout"]
    warnings: list[str] = []
    if process.returncode != 0:
        return "", [process.stderr.decode("utf-8", errors="replace").strip() or "pdftotext failed"]
    if process.stderr:
        warnings.append(process.stderr.decode("utf-8", errors="replace").strip())
    return process.stdout.decode("utf-8", errors="replace"), warnings


def pdf_page_count(source: Path, text: str) -> int:
    executable = shutil.which("pdfinfo")
    if executable:
        try:
            process = subprocess.run([executable, str(source)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=20)
            match = re.search(r"^Pages:\s+(\d+)", process.stdout.decode("utf-8", errors="replace"), re.M)
            if process.returncode == 0 and match:
                return int(match.group(1))
        except subprocess.TimeoutExpired:
            pass
    count = len(text.split("\f"))
    if text.endswith("\f"):
        count -= 1
    return max(1, count)


def selected_pdf_pages(selectors: list[str], page_count: int) -> set[int]:
    selected: set[int] = set()
    for selector in selectors:
        if selector.startswith("page:"):
            selected.update(parse_pages(selector[5:]))
    return selected if selected else set(range(1, page_count + 1))


def ocr_pdf_pages(source: Path, work: Path, pages: set[int]) -> tuple[dict[int, str], list[str], list[str]]:
    renderer = shutil.which("pdftoppm")
    ocr = shutil.which("tesseract")
    if not renderer or not ocr:
        return {}, [], ["OCR fallback unavailable: both pdftoppm and tesseract are required"]
    texts: dict[int, str] = {}
    warnings: list[str] = []
    errors: list[str] = []
    ordered_pages = sorted(pages)
    if len(ordered_pages) > 8:
        errors.append("OCR page cap exceeded; unprocessed low-text pages: " + ",".join(map(str, ordered_pages[8:])))
        ordered_pages = ordered_pages[:8]
    ocr_dir = work / "ocr_pages"
    ocr_dir.mkdir(parents=True, exist_ok=True)
    for page in ordered_pages:
        prefix = ocr_dir / f"page_{page:04d}"
        image = prefix.with_suffix(".png")
        try:
            process = subprocess.run(
                [renderer, "-f", str(page), "-l", str(page), "-singlefile", "-r", "180", "-png", str(source), str(prefix)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=30,
            )
        except subprocess.TimeoutExpired:
            errors.append(f"page {page}: pdftoppm exceeded 30 seconds")
            continue
        if process.returncode != 0:
            errors.append(f"page {page}: pdftoppm failed: " + process.stderr.decode("utf-8", errors="replace").strip())
            continue
        try:
            result = subprocess.run(
                [ocr, str(image), "stdout", "-l", "eng"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=45,
            )
        except subprocess.TimeoutExpired:
            errors.append(f"page {page}: tesseract exceeded 45 seconds")
            continue
        if result.returncode != 0:
            errors.append(f"page {page}: OCR failed: " + result.stderr.decode("utf-8", errors="replace").strip())
        else:
            texts[page] = result.stdout.decode("utf-8", errors="replace")
            warnings.append(f"page {page}: OCR-derived text requires visual verification")
    return texts, warnings, errors


def group_pdf_pages(text: str) -> list[dict[str, Any]]:
    raw_blocks: list[dict[str, Any]] = []
    for page_number, page_text in enumerate(text.split("\f"), 1):
        page_text = page_text.replace("\r\n", "\n").replace("\r", "\n")
        groups = re.split(r"\n\s*\n", page_text)
        block_number = 0
        for group in groups:
            lines = [line.strip() for line in group.splitlines() if line.strip()]
            if not lines:
                continue
            block_number += 1
            joined = "\n".join(lines)
            joined = re.sub(r"([A-Za-z])[-\u00ad]\n([a-z])", r"\1\2", joined)
            joined = normalize_space(joined.replace("\n", " "))
            if not joined:
                continue
            raw_blocks.append({
                "text": joined,
                "pages": [page_number],
                "source_path": f"pdf/page[{page_number}]/block[{block_number}]",
            })
    merged: list[dict[str, Any]] = []
    for block in raw_blocks:
        if merged:
            previous = merged[-1]
            continuation = (
                not re.search(r"[.!?:;][\]\)\"']?$", previous["text"])
                and bool(re.match(r"^[a-z,;)\]]", block["text"]))
                and len(block["text"]) > 30
            )
            if continuation:
                previous["text"] += " " + block["text"]
                previous["pages"] = sorted(set(previous["pages"] + block["pages"]))
                previous["source_path"] += "+" + block["source_path"]
                continue
        merged.append(block)
    return merged


def extract_pdf(source: Path, selectors: list[str], work: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    text, warnings = pdf_text_with_pdftotext(source)
    errors: list[str] = []
    page_count = pdf_page_count(source, text)
    selected_pages = selected_pdf_pages(selectors, page_count)
    out_of_range = sorted(page for page in selected_pages if page < 1 or page > page_count)
    if out_of_range:
        errors.append("requested PDF pages are out of range: " + ",".join(map(str, out_of_range)))
    page_texts = text.split("\f")
    if len(page_texts) > page_count and all(not item.strip() for item in page_texts[page_count:]):
        page_texts = page_texts[:page_count]
    while len(page_texts) < page_count:
        page_texts.append("")
    low_text_pages = [page for page in sorted(selected_pages) if 1 <= page <= page_count and len(re.sub(r"\s", "", page_texts[page - 1])) < 40]
    ocr_texts, ocr_warnings, ocr_errors = ocr_pdf_pages(source, work, set(low_text_pages)) if low_text_pages else ({}, [], [])
    warnings.extend(ocr_warnings)
    errors.extend(ocr_errors)
    for page, ocr_text in ocr_texts.items():
        if len(re.sub(r"\s", "", ocr_text)) > len(re.sub(r"\s", "", page_texts[page - 1])):
            page_texts[page - 1] = ocr_text.replace("\f", "\n")
    for page in low_text_pages:
        if len(re.sub(r"\s", "", page_texts[page - 1])) < 40:
            errors.append(f"page {page}: insufficient verified text after extraction/OCR; missing content remains outside the translation denominator")
    extraction_method = "pdftotext+targeted-ocr" if ocr_texts else "pdftotext"
    text = "\f".join(page_texts)
    blocks = group_pdf_pages(text)
    inventory: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    sentences: list[dict[str, Any]] = []
    for number, block in enumerate(blocks, 1):
        paragraph_id = f"P{number:05d}"
        kind = "pdf_heading" if len(block["text"]) < 100 and not re.search(r"[.!?]$", block["text"]) else "pdf_paragraph"
        record = {
            "paragraph_id": paragraph_id,
            "source_path": block["source_path"],
            "tag": "pdf-block",
            "kind": kind,
            "section": "",
            "container_ids": [],
            "ancestor_tags": ["pdf"],
            "page": block["pages"][0],
            "pages": block["pages"],
        }
        record["selected"] = selected_by_scope(record, selectors, "pdf")
        inventory.append({key: value for key, value in record.items() if key != "ancestor_tags"})
        if not record["selected"]:
            continue
        tokenized = block["text"]
        full_record = {key: value for key, value in record.items() if key not in {"ancestor_tags", "selected"}}
        full_record.update({
            "source": block["text"], "source_text": block["text"],
            "translation_input": tokenized, "tokens": {},
            "source_sha256": hashlib.sha256(block["text"].encode("utf-8")).hexdigest(),
        })
        records.append(full_record)
        for sentence_number, piece in enumerate(split_sentences(tokenized), 1):
            sentences.append({
                "sentence_id": f"{paragraph_id}.S{sentence_number:03d}",
                "paragraph_id": paragraph_id,
                "sentence_index": sentence_number,
                "source_path": block["source_path"],
                "kind": kind,
                "section": "",
                "page": block["pages"][0],
                "pages": block["pages"],
                "source": piece,
                "source_text": piece,
                "translation_input": piece,
                "token_keys": [],
            })
    warnings.append("PDF reading order, equations, and table geometry require source-page verification when relevant")
    info = {
        "path": str(source), "type": "pdf", "sha256": sha256(source),
        "inventory_blocks": len(inventory), "selected_blocks": len(records),
        "selected_sentences": len(sentences), "extraction_warnings": warnings,
        "extraction_errors": errors, "selected_pages": sorted(selected_pages),
        "extraction_method": extraction_method, "text_characters": len(text),
    }
    return inventory, records, sentences, info


def normalize_term(item: Any, number: int) -> dict[str, Any] | None:
    if isinstance(item, dict):
        source = item.get("source") or item.get("source_term") or item.get("english") or item.get("en") or item.get("term")
        target = item.get("target") or item.get("target_term") or item.get("chinese") or item.get("zh") or item.get("translation")
        if not isinstance(source, str) or not isinstance(target, str) or not source.strip() or not target.strip():
            return None
        return {
            "term_id": str(item.get("term_id") or item.get("id") or f"TERM{number:04d}"),
            "source": source.strip(), "target": target.strip(),
            "source_aliases": item.get("source_aliases") if isinstance(item.get("source_aliases"), list) else [],
            "forbidden_targets": item.get("forbidden_targets") if isinstance(item.get("forbidden_targets"), list) else [],
            "locked": bool(item.get("locked", True)),
            "note": str(item.get("note") or ""),
        }
    if isinstance(item, (list, tuple)) and len(item) >= 2:
        return {
            "term_id": f"TERM{number:04d}", "source": str(item[0]).strip(),
            "target": str(item[1]).strip(), "source_aliases": [],
            "forbidden_targets": [], "locked": True, "note": "",
        }
    return None


def terms_from_any(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        if any(key in data for key in ("source", "source_term", "english", "en", "term")) and any(key in data for key in ("target", "target_term", "chinese", "zh", "translation")):
            term = normalize_term(data, 1)
            return [term] if term else []
        for key in ("terms", "glossary", "terminology", "entries"):
            if key in data:
                return terms_from_any(data[key])
        pairs = []
        for key, value in data.items():
            if isinstance(value, str):
                pairs.append([key, value])
        return [term for number, item in enumerate(pairs, 1) if (term := normalize_term(item, number))]
    if isinstance(data, list):
        return [term for number, item in enumerate(data, 1) if (term := normalize_term(item, number))]
    return []


def parse_glossary_file(path: Path) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    suffix = path.suffix.lower()
    if suffix == ".json":
        try:
            return terms_from_any(json.loads(text))
        except json.JSONDecodeError:
            return []
    rows: list[list[str]] = []
    if suffix in {".csv", ".tsv"}:
        try:
            dialect = csv.excel_tab if suffix == ".tsv" else csv.excel
            rows = [row for row in csv.reader(text.splitlines(), dialect=dialect) if row]
        except csv.Error:
            rows = []
    elif suffix == ".md":
        for line in text.splitlines():
            if line.strip().startswith("|") and not re.match(r"^\s*\|?\s*:?-+", line):
                rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    else:
        for line in text.splitlines():
            if "\t" in line:
                rows.append(line.split("\t"))
            elif "=>" in line:
                rows.append(line.split("=>", 1))
    if not rows:
        return []
    header = [cell.strip().lower() for cell in rows[0]]
    source_headers = {"source", "source_term", "english", "en", "term", "原文", "英文"}
    target_headers = {"target", "target_term", "chinese", "zh", "translation", "译文", "中文"}
    if len(header) >= 2 and header[0] in source_headers and header[1] in target_headers:
        rows = rows[1:]
    return [term for number, row in enumerate(rows, 1) if len(row) >= 2 and (term := normalize_term(row[:2], number))]


def merge_terms(term_lists: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for terms in term_lists:
        for term in terms:
            key = term["source"].casefold()
            if key in merged:
                previous = merged[key]
                if previous["target"] != term["target"]:
                    previous["note"] = (previous["note"] + " Conflicting supplied target: " + term["target"]).strip()
                    previous["conflict"] = True
                continue
            term = dict(term)
            term["term_id"] = f"TERM{len(merged) + 1:04d}"
            merged[key] = term
    return list(merged.values())


def discover_glossaries(input_dir: Path, case: dict[str, Any], explicit: str | None) -> list[dict[str, Any]]:
    lists: list[list[dict[str, Any]]] = []
    for key in ("glossary", "terminology", "terms"):
        if key in case:
            value = case[key]
            if isinstance(value, str) and (input_dir / value).is_file():
                lists.append(parse_glossary_file(input_dir / value))
            else:
                lists.append(terms_from_any(value))
    paths: list[Path] = []
    if explicit:
        paths.append(Path(explicit))
    else:
        for path in sorted(input_dir.rglob("*")):
            if path.is_file() and re.search(r"glossar|terminolog|terms|术语|词表", path.name, re.I):
                if path.suffix.lower() in {".json", ".csv", ".tsv", ".md", ".txt"}:
                    paths.append(path)
    for path in paths:
        if path.is_file():
            lists.append(parse_glossary_file(path))
    return merge_terms(lists)


def find_source(input_dir: Path, case: dict[str, Any], explicit: str | None) -> Path:
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise ValueError(f"Source file does not exist: {path}")
        return path
    candidates = [
        path for path in sorted(input_dir.rglob("*"))
        if path.is_file() and path.suffix.lower() in {".xml", ".nxml", ".pdf"}
    ]
    if len(candidates) == 1:
        return candidates[0]
    for key in ("source", "paper", "material", "source_file", "pdf", "xml"):
        value = case.get(key)
        if isinstance(value, str):
            matches = [path for path in candidates if str(path).endswith(value) or path.name == value]
            if len(matches) == 1:
                return matches[0]
    if not candidates:
        raise ValueError("No XML, NXML, or PDF source was found under the input directory")
    raise ValueError("Multiple possible sources found; pass --source explicitly: " + ", ".join(str(path) for path in candidates))


def get_case_id(case: dict[str, Any]) -> str:
    for key in ("case_id", "id", "caseId"):
        if case.get(key) is not None:
            return str(case[key])
    return "unknown_case_id"


def detect_target_language(case: dict[str, Any], task: str, override: str | None) -> str:
    if override:
        return override
    for key in ("target_language", "target_lang", "target"):
        if isinstance(case.get(key), str):
            return str(case[key])
    match = re.search(r"(?:target(?:_language|\s+language)?|目标语言)\s*[:：]\s*([A-Za-z\u4e00-\u9fff-]+)", task, re.I)
    if match:
        return match.group(1)
    return "zh-CN"


def is_chinese_target(language: str) -> bool:
    return language.lower() in {"zh", "zh-cn", "zh-hans", "chinese", "中文", "简体中文"}


def load_work(work: Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    manifest = read_json(work / "manifest.json")
    if not isinstance(manifest, dict):
        raise ValueError("manifest.json is missing; run prepare first")
    inventory = read_json(work / "inventory.json", [])
    paragraphs = read_json(work / "paragraphs.json", [])
    sentences = read_json(work / "sentences.json", [])
    translations = read_json(work / "translations.json", {})
    return manifest, inventory, paragraphs, sentences, translations


def source_terms(sentence: dict[str, Any], terms: list[dict[str, Any]]) -> list[dict[str, Any]]:
    source = sentence["source_text"].casefold()
    expected = []
    for term in terms:
        variants = [term["source"]] + [str(value) for value in term.get("source_aliases", [])]
        if any(re.search(r"(?<![A-Za-z0-9])" + re.escape(variant.casefold()) + r"(?![A-Za-z0-9])", source) for variant in variants if variant):
            expected.append(term)
    return expected


def protected_preview(value: str, limit: int = 100) -> str:
    compact = normalize_space(value)
    return compact if len(compact) <= limit else compact[: limit - 1] + "…"


def make_next_batch(work: Path, max_chars: int) -> dict[str, Any]:
    if max_chars < 200:
        raise ValueError("max_chars must be at least 200")
    manifest, _, paragraphs, sentences, translations = load_work(work)
    paragraph_map = {paragraph["paragraph_id"]: paragraph for paragraph in paragraphs}
    terms = read_json(work / "terminology.json", [])
    items: list[dict[str, Any]] = []
    total = 0
    oversized = False
    for sentence in sentences:
        existing = translations.get(sentence["sentence_id"])
        if existing and existing.get("status") == "untranslated":
            continue  # an explicit terminal state; coverage remains incomplete and carries its reason
        if existing and existing.get("status") in {"translated", "needs_review"} and existing.get("translation"):
            continue
        matched_terms = source_terms(sentence, terms)
        item = {
            "sentence_id": sentence["sentence_id"],
            "source_path": sentence["source_path"],
            "section": sentence["section"],
            "kind": sentence["kind"],
            "source": sentence["translation_input"],
            "expected_terms": [{"term_id": term["term_id"], "source": term["source"], "target": term["target"], "note": term.get("note", "")} for term in matched_terms if term.get("locked", True)],
            "suggested_terms": [{"term_id": term["term_id"], "source": term["source"], "target": term["target"], "note": term.get("note", "")} for term in matched_terms if not term.get("locked", True)],
            "protected_tokens": {key: protected_preview(paragraph_map[sentence["paragraph_id"]]["tokens"].get(key, "")) for key in sentence["token_keys"]},
            "protected_tokens_are_previews": True,
        }
        # Count the actual serialized context, not only visible source characters.
        size = len(json.dumps(item, ensure_ascii=False))
        if items and total + size > max_chars:
            break
        if size > max_chars:
            oversized = True  # a single sentence is indivisible; never split its protected markup
        items.append(item)
        total += size
        if total >= max_chars:
            break
    batch_id = "B_" + (items[0]["sentence_id"] if items else "COMPLETE")
    batch = {
        "batch_id": batch_id,
        "case_id": manifest["case_id"],
        "target_language": manifest["target_language"],
        "instruction": "Translate each source literally and completely. Preserve every [[Tnnn]] token exactly once with its original content. Use every locked expected target term where its source occurs; suggested_terms are unlocked proposals requiring judgment. Protected-token values are previews only; restoration uses the original work state. Do not add, omit, summarize, or renumber content. If genuinely untranslatable, set translation to null, status to untranslated, and give a reason.",
        "serialized_item_characters": total,
        "contains_oversized_indivisible_item": oversized,
        "items": items,
        "patch_format": {"batch_id": batch_id, "translations": [{"sentence_id": "P00001.S001", "translation": "target text with unchanged [[Tnnn]] tokens", "status": "translated", "note": ""}]},
    }
    atomic_json(work / "current_batch.json", batch)
    return batch


def strip_tokens(text: str) -> str:
    return TOKEN_RE.sub("", text)


def normalize_number(value: str) -> str:
    """Canonicalize only spelling, never decimal precision or scientific value."""
    normalized = value.replace(",", "").replace("−", "-")
    return re.sub(r"^([-+]?)\.", r"\g<1>0.", normalized)


def number_counter(text: str) -> Counter[str]:
    return Counter(normalize_number(value) for value in NUMBER_RE.findall(strip_tokens(text)))


def normalize_unit(value: str) -> str:
    """Treat common temperature spellings as symbols; keep all other units exact."""
    normalized = re.sub(r"\s+", " ", value.replace("μ", "µ").replace("u", "µ")).strip()
    if re.fullmatch(r"(?:degrees?\s+Celsius|degrees?\s+C|deg\.?\s*C|°\s*C|℃)", normalized):
        return "°C"
    if re.fullmatch(r"(?:degrees?\s+Fahrenheit|degrees?\s+F|deg\.?\s*F|°\s*F|℉)", normalized):
        return "°F"
    return normalized


def unit_counter(text: str) -> Counter[str]:
    return Counter(normalize_unit(value) for value in UNIT_RE.findall(strip_tokens(text)))


def term_issue(sentence: dict[str, Any], translation_plain: str, terms: list[dict[str, Any]]) -> list[dict[str, Any]]:
    issues: list[str] = []
    expected = source_terms(sentence, terms)
    licensed_targets = {term["target"] for term in expected}
    for term in expected:
        if not term.get("locked", True):
            continue
        if term["target"] not in translation_plain:
            issues.append(f"missing locked target {term['target']} for {term['source']}")
        for forbidden in term.get("forbidden_targets", []):
            if forbidden and forbidden in translation_plain and forbidden != term["target"] and forbidden not in licensed_targets:
                issues.append(f"forbidden target variant {forbidden} for {term['source']}")
    return issues


def audit_sentence(sentence: dict[str, Any], translation: dict[str, Any], terms: list[dict[str, Any]], chinese: bool) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    target_tokenized = translation.get("translation_tokenized") or ""
    target = translation.get("translation_text") or plain_from_markup(translation.get("translation") or "")
    base = {
        "sentence_id": sentence["sentence_id"], "paragraph_id": sentence["paragraph_id"],
        "source_path": sentence["source_path"], "page": sentence.get("page"),
    }

    def add(kind: str, severity: str, message: str) -> None:
        issues.append({**base, "issue_id": f"{sentence['sentence_id']}:{kind}", "type": kind, "severity": severity, "message": message})

    source_numbers = number_counter(sentence["translation_input"])
    target_numbers = number_counter(target_tokenized)
    if source_numbers != target_numbers:
        add("number_or_unit_mismatch", "error", f"source numbers {dict(source_numbers)}; target numbers {dict(target_numbers)}")
    source_units = unit_counter(sentence["translation_input"])
    target_units = unit_counter(target_tokenized)
    if source_units != target_units:
        add("unit_mismatch", "error", f"source units {dict(source_units)}; target units {dict(target_units)}")
    source_citations = [normalize_space(value) for value in CITATION_RE.findall(strip_tokens(sentence["translation_input"]))]
    target_citations = [normalize_space(value) for value in CITATION_RE.findall(strip_tokens(target_tokenized))]
    if Counter(source_citations) != Counter(target_citations):
        add("citation_marker_mismatch", "error", f"source markers {source_citations}; target markers {target_citations}")
    for message in term_issue(sentence, target, terms):
        add("terminology_mismatch", "error", message)
    if chinese and NEG_SOURCE_RE.search(sentence["source_text"]) and not NEG_TARGET_RE.search(target):
        add("negation_or_limit_review", "warning", "source contains a negation/limit cue but no corresponding target cue was detected; compare assertion scope")
    if chinese:
        for kind, source_pattern, target_pattern in RELATION_CHECKS:
            if source_pattern.search(sentence["source_text"]) and not target_pattern.search(target):
                add(kind, "warning", "source contains a relation/hedging cue but no corresponding target cue was detected; verify relation direction and strength")
    if chinese and len(re.findall(r"\b[A-Za-z]{2,}\b", sentence["source_text"])) >= 4 and not CJK_RE.search(target):
        add("possible_untranslated_text", "warning", "target has no Chinese characters despite a multiword alphabetic source")
    if translation.get("note"):
        add("translator_note", "info", str(translation["note"]))
    if translation.get("status") == "needs_review":
        add("translator_flagged", "warning", str(translation.get("reason") or "translator requested review"))
    return issues


def fresh_expected_ids(manifest: dict[str, Any]) -> tuple[set[str], set[str] | None, str | None, str]:
    """Recheck source identity and coverage without trusting mutable sentence state.

    XML sentence IDs are recomputed from the unchanged source. PDF reading order is
    not assumed reproducible, so its prepared sentence-ID inventory is the stored
    denominator; a source hash mismatch still invalidates that inventory.
    """
    stored_paragraphs = set(manifest.get("selected_paragraph_ids", []))
    stored_sentence_values = manifest.get("selected_sentence_ids")
    stored_sentences = set(stored_sentence_values) if isinstance(stored_sentence_values, list) else None
    source_info = manifest.get("source_info", {})
    source_type = source_info.get("type")
    try:
        source = Path(source_info["path"])
        if sha256(source) != source_info["sha256"]:
            return stored_paragraphs, stored_sentences, "source file hash changed after preparation", "source_hash_mismatch"
        if source_type == "xml":
            inventory, _, fresh_sentences, _ = extract_xml(source, manifest.get("selectors", []))
            return (
                {item["paragraph_id"] for item in inventory if item["selected"]},
                {item["sentence_id"] for item in fresh_sentences},
                None,
                "inventory_recheck_failed",
            )
        return stored_paragraphs, stored_sentences, None, "inventory_recheck_failed"
    except Exception as exc:  # an audit failure must be explicit, not silently ignored
        return stored_paragraphs, stored_sentences, str(exc), "inventory_recheck_failed"


def build_audit(manifest: dict[str, Any], inventory: list[dict[str, Any]], paragraphs: list[dict[str, Any]], sentences: list[dict[str, Any]], translations: dict[str, Any], terms: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    expected_ids, independent_sentence_ids, fresh_error, fresh_error_type = fresh_expected_ids(manifest)
    actual_ids = {item["paragraph_id"] for item in paragraphs}
    actual_sentence_values = [item["sentence_id"] for item in sentences]
    actual_sentence_ids = set(actual_sentence_values)
    expected_sentence_ids = independent_sentence_ids if independent_sentence_ids is not None else actual_sentence_ids
    missing_paragraphs = sorted(expected_ids - actual_ids)
    unexpected_paragraphs = sorted(actual_ids - expected_ids)
    missing_sentences = sorted(expected_sentence_ids - actual_sentence_ids)
    unexpected_sentences = sorted(actual_sentence_ids - expected_sentence_ids)
    duplicate_sentences = sorted(sentence_id for sentence_id, count in Counter(actual_sentence_values).items() if count > 1)
    untranslated: list[str] = []
    translated_sentence_ids: set[str] = set()
    issues: list[dict[str, Any]] = []
    error_count = 0
    warning_count = 0
    for sentence in sentences:
        sentence_id = sentence["sentence_id"]
        if sentence_id in unexpected_sentences:
            continue
        translation = translations.get(sentence_id)
        if not translation or translation.get("status") not in {"translated", "needs_review"} or not translation.get("translation"):
            untranslated.append(sentence_id)
            if translation and translation.get("status") == "untranslated":
                issues.append({
                    "issue_id": f"{sentence_id}:source_untranslated",
                    "paragraph_id": sentence["paragraph_id"], "sentence_id": sentence_id,
                    "source_path": sentence["source_path"], "page": sentence.get("page"),
                    "type": "source_untranslated", "severity": "error",
                    "message": str(translation.get("reason") or "explicitly untranslated; no reason supplied"),
                })
                error_count += 1
            continue
        translated_sentence_ids.add(sentence_id)
        sentence_issues = audit_sentence(sentence, translation, terms, is_chinese_target(manifest["target_language"]))
        issues.extend(sentence_issues)
        error_count += sum(issue["severity"] == "error" for issue in sentence_issues)
        warning_count += sum(issue["severity"] == "warning" for issue in sentence_issues)

    incomplete_paragraph_set = {sentence["paragraph_id"] for sentence in sentences if sentence["sentence_id"] in set(untranslated)}
    incomplete_paragraph_set.update(sentence_id.rsplit(".S", 1)[0] for sentence_id in missing_sentences)
    incomplete_paragraphs = sorted(incomplete_paragraph_set)
    for paragraph_id in sorted(set(missing_paragraphs) | set(incomplete_paragraphs)):
        inventory_item = next((item for item in inventory if item["paragraph_id"] == paragraph_id), {})
        issues.append({
            "issue_id": f"{paragraph_id}:coverage", "paragraph_id": paragraph_id,
            "sentence_id": None, "source_path": inventory_item.get("source_path", "unknown"),
            "page": inventory_item.get("page"), "type": "incomplete_coverage",
            "severity": "error", "message": "required paragraph is missing or has missing/untranslated sentences",
        })
        error_count += 1
    for paragraph_id in unexpected_paragraphs:
        inventory_item = next((item for item in inventory if item["paragraph_id"] == paragraph_id), {})
        issues.append({
            "issue_id": f"{paragraph_id}:unexpected", "paragraph_id": paragraph_id,
            "sentence_id": None, "source_path": inventory_item.get("source_path", "unknown"),
            "page": inventory_item.get("page"), "type": "unexpected_paragraph", "severity": "error",
            "message": "paragraph is absent from the independently recomputed or stored scope denominator",
        })
        error_count += 1
    for sentence_id in missing_sentences:
        paragraph_id = sentence_id.rsplit(".S", 1)[0]
        inventory_item = next((item for item in inventory if item["paragraph_id"] == paragraph_id), {})
        issues.append({
            "issue_id": f"{sentence_id}:missing", "paragraph_id": paragraph_id, "sentence_id": sentence_id,
            "source_path": inventory_item.get("source_path", "unknown"), "page": inventory_item.get("page"),
            "type": "missing_sentence", "severity": "error",
            "message": "source-derived sentence is absent from mutable extraction/output state; rerun prepare in a new work directory if state was truncated",
        })
        error_count += 1
    for sentence_id in unexpected_sentences:
        sentence = next(item for item in sentences if item["sentence_id"] == sentence_id)
        issues.append({
            "issue_id": f"{sentence_id}:unexpected", "paragraph_id": sentence["paragraph_id"], "sentence_id": sentence_id,
            "source_path": sentence["source_path"], "page": sentence.get("page"),
            "type": "unexpected_sentence", "severity": "error",
            "message": "sentence is absent from the source-derived or stored scope denominator",
        })
        error_count += 1
    for sentence_id in duplicate_sentences:
        sentence = next(item for item in sentences if item["sentence_id"] == sentence_id)
        issues.append({
            "issue_id": f"{sentence_id}:duplicate", "paragraph_id": sentence["paragraph_id"], "sentence_id": sentence_id,
            "source_path": sentence["source_path"], "page": sentence.get("page"),
            "type": "duplicate_sentence_inventory", "severity": "error",
            "message": "mutable sentence inventory contains the same stable ID more than once",
        })
        error_count += 1
    if fresh_error:
        issues.append({"issue_id": "source:inventory", "type": fresh_error_type, "severity": "error", "message": fresh_error, "paragraph_id": None, "sentence_id": None, "source_path": manifest["source_info"]["path"], "page": None})
        error_count += 1
    for error in manifest["source_info"].get("extraction_errors", []):
        issues.append({"issue_id": f"source:error:{len(issues)}", "type": "source_extraction_error", "severity": "error", "message": error, "paragraph_id": None, "sentence_id": None, "source_path": manifest["source_info"]["path"], "page": None})
        error_count += 1
    for warning in manifest["source_info"].get("extraction_warnings", []):
        issues.append({"issue_id": f"source:warning:{len(issues)}", "type": "source_extraction_warning", "severity": "warning", "message": warning, "paragraph_id": None, "sentence_id": None, "source_path": manifest["source_info"]["path"], "page": None})
        warning_count += 1
    for term in terms:
        if term.get("conflict"):
            issues.append({"issue_id": f"{term['term_id']}:conflict", "type": "glossary_conflict", "severity": "error", "message": term["note"], "paragraph_id": None, "sentence_id": None, "source_path": None, "page": None})
            error_count += 1
    expected_sentence_count = len(expected_sentence_ids)
    if expected_sentence_count == 0:
        issues.append({"issue_id": "scope:empty", "type": "empty_scope", "severity": "error", "message": "the actual source and selectors produced no sentences; resolve the source/scope or record the material defect", "paragraph_id": None, "sentence_id": None, "source_path": manifest["source_info"]["path"], "page": None})
        error_count += 1
    translated_count = len(translated_sentence_ids & expected_sentence_ids)
    if fresh_error and independent_sentence_ids is not None:
        sentence_denominator = "prepared_inventory_after_source_recheck_failure"
    elif independent_sentence_ids is not None and manifest["source_info"].get("type") == "xml":
        sentence_denominator = "fresh_source_reparse"
    elif independent_sentence_ids is not None:
        sentence_denominator = "prepared_sentence_inventory"
    else:
        sentence_denominator = "legacy_mutable_inventory_without_independent_sentence_ids"
    audit = {
        "generated_at": utc_now(),
        "scope_selectors": manifest.get("selectors", []),
        "expected_paragraphs": len(expected_ids),
        "extracted_selected_paragraphs": len(actual_ids),
        "expected_sentences": expected_sentence_count,
        "extracted_selected_sentences": len(actual_sentence_ids),
        "translated_sentences": translated_count,
        "sentence_coverage": translated_count / expected_sentence_count if expected_sentence_count else 0.0,
        "paragraph_coverage": max(0, len(expected_ids) - len(set(missing_paragraphs) | set(incomplete_paragraphs))) / len(expected_ids) if expected_ids else 0.0,
        "missing_paragraph_ids": missing_paragraphs,
        "unexpected_paragraph_ids": unexpected_paragraphs,
        "missing_sentence_ids": missing_sentences,
        "unexpected_sentence_ids": unexpected_sentences,
        "duplicate_sentence_ids": duplicate_sentences,
        "untranslated_sentence_ids": untranslated,
        "sentence_denominator": sentence_denominator,
        "error_count": error_count,
        "warning_count": warning_count,
        "passed": expected_sentence_count > 0 and not missing_paragraphs and not unexpected_paragraphs and not missing_sentences and not unexpected_sentences and not duplicate_sentences and not untranslated and error_count == 0 and not fresh_error,
        "note": "Passed means only that the implemented structural and per-sentence checks passed; it is not a proof of semantic equivalence.",
    }
    return audit, issues


def build_default_result(manifest: dict[str, Any], paragraphs: list[dict[str, Any]], sentences: list[dict[str, Any]], translations: dict[str, Any], terms: list[dict[str, Any]], audit: dict[str, Any], issues: list[dict[str, Any]], changes: list[dict[str, Any]]) -> dict[str, Any]:
    paragraph_output: list[dict[str, Any]] = []
    sentence_output: list[dict[str, Any]] = []
    issue_ids_by_sentence: dict[str, list[str]] = {}
    for issue in issues:
        if issue.get("sentence_id"):
            issue_ids_by_sentence.setdefault(issue["sentence_id"], []).append(issue["issue_id"])
    inventory_incomplete_paragraphs = set(audit.get("unexpected_paragraph_ids", []))
    inventory_incomplete_paragraphs.update(sentence_id.rsplit(".S", 1)[0] for sentence_id in audit.get("missing_sentence_ids", []))
    for paragraph in paragraphs:
        related = [sentence for sentence in sentences if sentence["paragraph_id"] == paragraph["paragraph_id"]]
        translated_pieces: list[str] = []
        child_records: list[dict[str, Any]] = []
        for sentence in related:
            translation = translations.get(sentence["sentence_id"], {})
            target = translation.get("translation")
            if target:
                translated_pieces.append(target)
            child = {
                "sentence_id": sentence["sentence_id"],
                "paragraph_id": paragraph["paragraph_id"],
                "source_path": sentence["source_path"],
                "page": sentence.get("page"),
                "pages": sentence.get("pages", []),
                "source": sentence["source"],
                "source_text": sentence["source_text"],
                "translation": target,
                "translation_text": translation.get("translation_text"),
                "status": translation.get("status", "untranslated"),
                "reason": translation.get("reason") or None,
                "note": translation.get("note") or "",
                "issue_ids": issue_ids_by_sentence.get(sentence["sentence_id"], []),
            }
            for field_name, field_value in translation.get("contract_fields", {}).items():
                if field_name not in child:
                    child[field_name] = field_value
            child_records.append(child)
            sentence_output.append(child)
        complete = bool(related) and paragraph["paragraph_id"] not in inventory_incomplete_paragraphs and all(item.get("translation") for item in child_records)
        paragraph_output.append({
            "paragraph_id": paragraph["paragraph_id"], "source_path": paragraph["source_path"],
            "kind": paragraph["kind"], "section": paragraph["section"],
            "page": paragraph.get("page"), "pages": paragraph.get("pages", []),
            "source": paragraph["source"], "source_text": paragraph["source_text"],
            "translation": (("" if is_chinese_target(manifest["target_language"]) else " ").join(translated_pieces) if translated_pieces else None),
            "status": "translated" if complete else "partial",
            "sentence_ids": [sentence["sentence_id"] for sentence in related],
            "sentences": child_records,
            "source_sha256": paragraph["source_sha256"],
        })
    status = "success" if audit["passed"] and audit["expected_sentences"] > 0 else "partial"
    return {
        "case_id": manifest["case_id"], "status": status,
        "paragraphs": paragraph_output, "sentences": sentence_output,
        "terminology": terms,
        "sources": [{
            "source_id": "SOURCE001", "path": manifest["source_info"]["path"],
            "type": manifest["source_info"]["type"], "sha256": manifest["source_info"]["sha256"],
            "scope_selectors": manifest.get("selectors", []),
        }],
        "uncertainty": issues,
        "needs_human_review": [issue for issue in issues if issue["severity"] in {"error", "warning"}],
        "audit": audit, "change_records": changes,
        "output_files": ["result.json", "bilingual.md", "alignment.jsonl", "terminology.json", "audit.json"],
    }


def contract_schema(case: dict[str, Any]) -> dict[str, Any] | None:
    contract = case.get("output_contract")
    if contract is None:
        return None
    if isinstance(contract, dict):
        for key in ("result.json", "schema", "result_schema"):
            if isinstance(contract.get(key), dict):
                return contract_schema({"output_contract": contract[key]})
        if isinstance(contract.get("properties"), dict):
            return contract
        if isinstance(contract.get("fields"), list):
            properties = {}
            for field in contract["fields"]:
                if isinstance(field, str):
                    properties[field] = {}
                elif isinstance(field, dict) and field.get("name"):
                    properties[str(field["name"])] = field.get("schema") if isinstance(field.get("schema"), dict) else {key: value for key, value in field.items() if key in {"type", "description", "items", "properties", "required"}}
            return {"type": "object", "properties": properties, "additionalProperties": contract.get("additionalProperties", True)}
        # A compact field -> type/description mapping.
        metadata = {"name", "description", "version", "format", "notes"}
        if contract and not set(contract).issubset(metadata):
            return {"type": "object", "properties": {str(key): (value if isinstance(value, dict) else {"type": value if value in {"string", "array", "object", "number", "integer", "boolean", "null"} else "string", "description": str(value)}) for key, value in contract.items() if key not in metadata}, "additionalProperties": True}
    if isinstance(contract, list):
        return {"type": "object", "properties": {str(item): {} for item in contract}, "additionalProperties": True}
    return None


def schema_kind(schema: dict[str, Any]) -> Any:
    kind = schema.get("type") if isinstance(schema, dict) else None
    if isinstance(kind, list):
        return next((value for value in kind if value != "null"), "null")
    return kind


def empty_for_schema(schema: dict[str, Any]) -> Any:
    kind = schema_kind(schema)
    if kind == "array":
        return []
    if kind == "object" or "properties" in schema:
        return {}
    if kind == "string":
        return ""
    if kind == "boolean":
        return False
    return None


def adapt_record(record: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return record
    output: dict[str, Any] = {}
    for name, child_schema in properties.items():
        child_schema = child_schema if isinstance(child_schema, dict) else {}
        lower = name.lower()
        if name in record:
            value = record[name]
            if schema_kind(child_schema) == "array" and isinstance(value, list) and isinstance(child_schema.get("items"), dict):
                output[name] = [adapt_record(item, child_schema["items"]) if isinstance(item, dict) else item for item in value]
            elif schema_kind(child_schema) == "object" and isinstance(value, dict) and child_schema.get("properties"):
                output[name] = adapt_record(value, child_schema)
            else:
                output[name] = value
        elif lower in {"id", "segment_id"}:
            output[name] = record.get("sentence_id") or record.get("paragraph_id")
        elif lower in {"original", "original_text", "english", "en", "text"}:
            output[name] = record.get("source_text")
        elif lower in {"source_markup", "source_xml"}:
            output[name] = record.get("source")
        elif lower in {"target", "target_text", "chinese", "zh", "translated_text"}:
            output[name] = record.get("translation")
        elif lower in {"target_plain", "translation_plain"}:
            output[name] = record.get("translation_text")
        elif lower in {"rationale", "translation_basis", "basis"}:
            rationale = record.get("note") or record.get("reason")
            output[name] = rationale or (None if name in schema.get("required", []) else empty_for_schema(child_schema))
        elif lower in {"translation_xml", "target_markup"}:
            output[name] = record.get("translation")
        elif lower in {"xpath", "xml_path", "locator", "location"}:
            output[name] = record.get("source_path")
        elif lower in {"evidence", "source", "provenance"} and isinstance(child_schema, dict) and child_schema.get("type") == "object":
            output[name] = {key: record.get(key) for key in child_schema.get("properties", {})}
        elif lower in {"issues", "warnings", "uncertainty"}:
            output[name] = record.get("issue_ids", [])
        else:
            # A required, unrecognized item field is unresolved, not a valid empty
            # placeholder. It can be supplied as an extra non-reserved patch key.
            output[name] = None if name in schema.get("required", []) else empty_for_schema(child_schema if isinstance(child_schema, dict) else {})
    return output


def project_field(name: str, schema: dict[str, Any], default: dict[str, Any]) -> Any:
    lower = name.lower()
    kind = schema_kind(schema)
    if lower in {"case_id", "caseid", "input_id"}:
        return default["case_id"]
    if lower in {"status", "run_status"}:
        return default["status"]
    if any(key in lower for key in ("sentence", "alignment")):
        records = default["sentences"]
    elif any(key in lower for key in ("paragraph", "translation", "segment", "bilingual", "units")):
        records = default["paragraphs"]
    else:
        records = None
    if records is not None and (kind == "array" or not kind):
        item_schema = schema.get("items", {}) if isinstance(schema, dict) else {}
        return [adapt_record(record, item_schema) for record in records]
    if any(key in lower for key in ("terminology", "glossary", "terms")):
        return default["terminology"]
    if any(key in lower for key in ("audit", "coverage", "validation")):
        return default["audit"]
    if any(key in lower for key in ("uncertain", "human_review", "review_queue", "issues", "warnings")):
        values = default["uncertainty"]
        if kind == "array" and isinstance(schema.get("items"), dict) and schema["items"].get("type") == "string":
            return [issue["message"] for issue in values]
        return values
    if lower in {"sources", "source_files", "provenance"}:
        return default["sources"]
    if any(key in lower for key in ("change", "history")):
        return default["change_records"]
    if "output" in lower or "artifact" in lower:
        return default["output_files"]
    return empty_for_schema(schema if isinstance(schema, dict) else {})


def project_result(case: dict[str, Any], default: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    schema = contract_schema(case)
    if not schema or not isinstance(schema.get("properties"), dict):
        result = dict(default)
        result.update(overrides)
        return result
    result: dict[str, Any] = {}
    for name, child_schema in schema["properties"].items():
        if name in overrides:
            result[name] = overrides[name]
        elif name in default and not isinstance(child_schema, dict):
            result[name] = default[name]
        else:
            result[name] = project_field(name, child_schema if isinstance(child_schema, dict) else {}, default)
    if "case_id" not in result:
        result["case_id"] = default["case_id"]
    if schema.get("additionalProperties", True):
        for name in ("status", "sources", "uncertainty", "change_records"):
            result.setdefault(name, overrides.get(name, default[name]))
        for name, value in overrides.items():
            result.setdefault(name, value)
    return result


def known_contract_field(name: str) -> bool:
    lower = name.lower()
    return (
        lower in {"case_id", "caseid", "input_id", "status", "run_status", "sources", "source_files", "provenance"}
        or any(key in lower for key in ("sentence", "alignment", "paragraph", "translation", "segment", "bilingual", "units", "terminology", "glossary", "terms", "audit", "coverage", "validation", "uncertain", "human_review", "review_queue", "issues", "warnings", "change", "history", "output", "artifact"))
    )


def validate_contract_result(result: dict[str, Any], schema: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []

    def add(kind: str, path: str, message: str, severity: str = "error") -> None:
        issues.append({"issue_id": f"contract:{path}:{kind}", "type": kind, "severity": severity, "message": message, "paragraph_id": None, "sentence_id": None, "source_path": None, "page": None})

    def validate(value: Any, spec: dict[str, Any], path: str) -> None:
        if not isinstance(spec, dict):
            return
        allowed = spec.get("type")
        allowed_types = allowed if isinstance(allowed, list) else ([allowed] if allowed else [])
        if value is None:
            if allowed_types and "null" not in allowed_types:
                add("contract_type_mismatch", path, f"null is not permitted by declared type {allowed_types}")
            return
        checks = {
            "string": lambda item: isinstance(item, str),
            "array": lambda item: isinstance(item, list),
            "object": lambda item: isinstance(item, dict),
            "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
            "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
            "boolean": lambda item: isinstance(item, bool),
            "null": lambda item: item is None,
        }
        if allowed_types and not any(checks.get(kind, lambda item: True)(value) for kind in allowed_types):
            add("contract_type_mismatch", path, f"value type {type(value).__name__} does not satisfy {allowed_types}")
            return
        if isinstance(value, dict):
            properties = spec.get("properties", {})
            for required in spec.get("required", []):
                if required not in value:
                    add("required_contract_field_missing", f"{path}.{required}", "required field is absent")
            if isinstance(properties, dict):
                for key, child in properties.items():
                    if key in value:
                        validate(value[key], child, f"{path}.{key}")
        elif isinstance(value, list) and isinstance(spec.get("items"), dict):
            for index, item in enumerate(value):
                validate(item, spec["items"], f"{path}[{index}]")

    validate(result, schema, "result")
    required_names = set(schema.get("required", []))
    for name in schema.get("properties", {}):
        if name not in result or known_contract_field(name):
            continue
        value = result[name]
        if value is None or value == "" or value == [] or value == {}:
            consequential = name in required_names or any(cue in name.lower() for cue in ("answer", "result", "summary", "question"))
            add(
                "required_contract_field_unresolved" if consequential else "optional_contract_field_unresolved",
                str(name),
                "a task-specific field has no actual value; supply it through result_overrides.json with evidence or an explicit uncertainty record",
                "error" if consequential else "warning",
            )
    return issues


def bilingual_markdown(default: dict[str, Any]) -> str:
    lines = [
        "# Evidence-aligned bilingual translation", "",
        f"- Case ID: `{default['case_id']}`",
        f"- Status: **{default['status']}**",
        f"- Source: `{default['sources'][0]['path']}`",
        f"- Coverage: {default['audit']['translated_sentences']}/{default['audit']['expected_sentences']} sentences", "",
        "Each sentence retains its stable source locator. `null` denotes an explicitly incomplete translation, not source content.", "",
    ]
    current_paragraph = None
    for sentence in default["sentences"]:
        if sentence["paragraph_id"] != current_paragraph:
            current_paragraph = sentence["paragraph_id"]
            lines.extend([f"## {current_paragraph}", "", f"Locator: `{sentence['source_path']}`", ""])
        lines.extend([
            f"### {sentence['sentence_id']}", "",
            f"**Source ({sentence['status']}):** {sentence['source']}", "",
            f"**Target:** {sentence['translation'] if sentence['translation'] is not None else '*Not translated; see uncertainty.*'}", "",
        ])
    lines.extend(["## Terminology", ""])
    for term in default["terminology"]:
        lines.append(f"- `{term['term_id']}`: {term['source']} → {term['target']}" + (f" — {term['note']}" if term.get("note") else ""))
    lines.extend(["", "## Uncertainty and review", ""])
    if not default["uncertainty"]:
        lines.append("No issues were reported by the implemented checks; semantic review may still be necessary.")
    for issue in default["uncertainty"]:
        lines.append(f"- **{issue['severity']} / {issue['type']}** — {issue.get('sentence_id') or issue.get('paragraph_id') or 'source'}: {issue['message']}")
    return "\n".join(lines) + "\n"


PROTECTED_OVERRIDE_NAMES = {
    "case_id", "caseid", "input_id", "status", "run_status",
    "paragraphs", "sentences", "translations", "alignment", "alignments", "segments", "bilingual",
    "terminology", "glossary", "terms", "sources", "source_files", "provenance",
    "uncertainty", "needs_human_review", "review_queue", "issues", "warnings",
    "audit", "coverage", "validation", "change_records", "changes", "history", "output_files", "artifacts",
}


def safe_result_overrides(overrides: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Allow task-specific answers, never replacement of deterministic run evidence."""
    safe: dict[str, Any] = {}
    issues: list[dict[str, Any]] = []
    for name, value in overrides.items():
        if str(name).casefold() not in PROTECTED_OVERRIDE_NAMES:
            safe[name] = value
            continue
        issues.append({
            "issue_id": f"override:{name}:protected", "type": "protected_override_rejected", "severity": "error",
            "message": f"script-owned field {name!r} cannot be replaced through result_overrides.json; use translation patches for content and preserve the honest computed status/evidence",
            "paragraph_id": None, "sentence_id": None, "source_path": None, "page": None,
        })
    return safe, issues


def write_outputs(work: Path, output: Path) -> dict[str, Any]:
    manifest, inventory, paragraphs, sentences, translations = load_work(work)
    terms = read_json(work / "terminology.json", [])
    changes = read_json(work / "changes.json", [])
    case = read_json(work / "case.json", {})
    raw_overrides = read_json(work / "result_overrides.json", {})
    if not isinstance(raw_overrides, dict):
        raise ValueError("result_overrides.json must contain a JSON object")
    overrides, protected_issues = safe_result_overrides(raw_overrides)
    audit, issues = build_audit(manifest, inventory, paragraphs, sentences, translations, terms)
    default = build_default_result(manifest, paragraphs, sentences, translations, terms, audit, issues, changes)
    result = project_result(case, default, overrides)
    schema = contract_schema(case)
    contract_issues = validate_contract_result(result, schema) if schema else []
    post_issues = protected_issues + contract_issues
    if post_issues:
        default["uncertainty"].extend(post_issues)
        default["needs_human_review"].extend(post_issues)
        error_delta = sum(issue["severity"] == "error" for issue in post_issues)
        warning_delta = sum(issue["severity"] == "warning" for issue in post_issues)
        audit["error_count"] += error_delta
        audit["warning_count"] += warning_delta
        if error_delta:
            audit["passed"] = False
            default["status"] = "partial"
        default["audit"] = audit
        result = project_result(case, default, overrides)
    output.mkdir(parents=True, exist_ok=True)
    # Value-first: durable structured output precedes optional readable artifacts.
    atomic_json(output / "result.json", result)
    atomic_text(output / "bilingual.md", bilingual_markdown(default))
    alignment_text = "".join(
        json.dumps(sentence, ensure_ascii=False) + "\n" for sentence in default["sentences"]
    )
    atomic_text(output / "alignment.jsonl", alignment_text)
    atomic_json(output / "terminology.json", terms)
    atomic_json(output / "audit.json", audit)
    atomic_json(work / "last_issues.json", default["uncertainty"])
    return {"status": default["status"], "audit": audit, "issue_count": len(default["uncertainty"]), "result": str(output / "result.json")}


def emergency_scaffold(case: dict[str, Any], output: Path, message: str) -> None:
    """Leave a compact, usable five-artifact partial result on preparation failure."""
    case_id = get_case_id(case)
    issue = {
        "issue_id": "initialization", "type": "incomplete_run", "severity": "error", "message": message,
        "paragraph_id": None, "sentence_id": None, "source_path": None, "page": None,
    }
    audit = {
        "generated_at": utc_now(), "expected_paragraphs": 0, "expected_sentences": 0,
        "translated_sentences": 0, "sentence_coverage": 0.0, "paragraph_coverage": 0.0,
        "error_count": 1, "warning_count": 0, "passed": False,
        "note": "Preparation did not complete; no source coverage is claimed.",
    }
    output_files = ["result.json", "bilingual.md", "alignment.jsonl", "terminology.json", "audit.json"]
    default = {
        "case_id": case_id, "status": "partial", "paragraphs": [], "sentences": [],
        "terminology": [], "sources": [], "uncertainty": [issue],
        "needs_human_review": [issue], "audit": audit, "change_records": [], "output_files": output_files,
    }
    result = project_result(case, default, {})
    # Value-first ordering also applies to the failure path.
    atomic_json(output / "result.json", result)
    atomic_text(
        output / "bilingual.md",
        f"# Incomplete translation\n\n- Case ID: `{case_id}`\n- Status: **partial**\n- Reason: {message}\n\n"
        "No source coverage or translation is claimed. Resolve the preparation error and rerun in a new work directory.\n",
    )
    atomic_text(output / "alignment.jsonl", "")
    atomic_json(output / "terminology.json", [])
    atomic_json(output / "audit.json", audit)


def command_prepare(args: argparse.Namespace) -> int:
    input_dir = Path(args.input).resolve()
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    case_path = input_dir / "case.json"
    case = read_json(case_path, {})
    if not isinstance(case, dict):
        raise ValueError("case.json must contain a JSON object")
    emergency_scaffold(case, output, "preparation has not completed")
    task_path = input_dir / "task.md"
    task = task_path.read_text(encoding="utf-8") if task_path.exists() else ""
    selectors = list(args.select or [])
    if args.scope:
        scope = read_json(Path(args.scope))
        if not isinstance(scope, dict) or not isinstance(scope.get("selectors"), list):
            raise ValueError("scope file must be an object with a selectors array")
        selectors = [str(item) for item in scope["selectors"]]
    if args.pages:
        selectors.append("page:" + args.pages)
    source = find_source(input_dir, case, args.source)
    terms = discover_glossaries(input_dir, case, args.glossary)
    additions_path = work / "terminology_additions.json"
    if additions_path.exists():
        additions = terms_from_any(read_json(additions_path, []))
        terms = merge_terms([terms, additions])
    if source.suffix.lower() in {".xml", ".nxml"}:
        inventory, paragraphs, sentences, source_info = extract_xml(source, selectors)
    elif source.suffix.lower() == ".pdf":
        inventory, paragraphs, sentences, source_info = extract_pdf(source, selectors, work)
    else:
        raise ValueError("supported source formats are XML, NXML, and PDF")
    target_language = detect_target_language(case, task, args.target_language)
    manifest = {
        "case_id": get_case_id(case), "target_language": target_language,
        "selectors": selectors, "selected_paragraph_ids": [item["paragraph_id"] for item in paragraphs],
        "selected_sentence_ids": [item["sentence_id"] for item in sentences],
        "source_info": source_info, "prepared_at": utc_now(), "work_dir": str(work),
        "scope_note": "IDs are assigned over the independent whole-document block inventory before scope filtering.",
    }
    atomic_json(work / "case.json", case)
    atomic_json(work / "task.md.json", {"text": task})
    atomic_json(work / "manifest.json", manifest)
    atomic_json(work / "inventory.json", inventory)
    atomic_json(work / "paragraphs.json", paragraphs)
    atomic_json(work / "sentences.json", sentences)
    atomic_json(work / "terminology.json", terms)
    atomic_json(work / "translations.json", {})
    atomic_json(work / "changes.json", [{"timestamp": utc_now(), "event": "prepare", "selected_paragraphs": len(paragraphs), "selected_sentences": len(sentences), "terms": len(terms)}])
    if not (work / "result_overrides.json").exists():
        atomic_json(work / "result_overrides.json", {})
    summary = write_outputs(work, output)
    print(json.dumps({"prepared": True, "source": str(source), "source_type": source_info["type"], "selected_paragraphs": len(paragraphs), "selected_sentences": len(sentences), "terms": len(terms), "status": summary["status"], "next": f"python3 {Path(__file__)} next --work {work}"}, ensure_ascii=False, indent=2))
    if not sentences:
        print("WARNING: scope produced no sentences; inspect task.md and selectors before translating", file=sys.stderr)
    return 0


def command_next(args: argparse.Namespace) -> int:
    batch = make_next_batch(Path(args.work).resolve(), args.max_chars)
    print(json.dumps(batch, ensure_ascii=False, indent=2))
    return 0 if batch["items"] else 3


def command_apply(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    manifest, inventory, paragraphs, sentences, translations = load_work(work)
    patch = read_json(Path(args.patch))
    if isinstance(patch, list):
        entries = patch
        batch_id = "unlabelled_patch"
    elif isinstance(patch, dict):
        entries = patch.get("translations") or patch.get("items")
        batch_id = str(patch.get("batch_id") or "unlabelled_patch")
    else:
        entries = None
        batch_id = "invalid_patch"
    if not isinstance(entries, list):
        raise ValueError("patch must be a list or an object containing a translations array")
    sentence_map = {sentence["sentence_id"]: sentence for sentence in sentences}
    paragraph_map = {paragraph["paragraph_id"]: paragraph for paragraph in paragraphs}
    seen: set[str] = set()
    accepted = 0
    rejected: list[dict[str, str]] = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("sentence_id"), str):
            rejected.append({"sentence_id": "unknown", "reason": "each entry must be an object with a string sentence_id"})
            continue
        sentence_id = entry["sentence_id"]
        if sentence_id in seen:
            rejected.append({"sentence_id": sentence_id, "reason": "duplicate sentence_id in patch"})
            continue
        seen.add(sentence_id)
        sentence = sentence_map.get(sentence_id)
        if not sentence:
            rejected.append({"sentence_id": sentence_id, "reason": "sentence_id is outside the prepared scope"})
            continue
        status = entry.get("status", "translated")
        if status not in {"translated", "needs_review", "untranslated"}:
            rejected.append({"sentence_id": sentence_id, "reason": "status must be translated, needs_review, or untranslated"})
            continue
        target = entry.get("translation")
        standard_item_fields = {"sentence_id", "translation", "status", "reason", "note"}
        deterministic_item_fields = {"case_id", "sentence_index", "paragraph_id", "source_path", "page", "pages", "source", "source_text", "kind", "section", "token_keys", "translation_text", "translation_tokenized", "issue_ids", "updated_at"}
        contract_fields = {
            str(key): value for key, value in entry.items()
            if key not in standard_item_fields and key not in deterministic_item_fields and "sha256" not in str(key).casefold()
        }
        if status == "untranslated":
            if (target is not None and target != "") or not entry.get("reason"):
                rejected.append({"sentence_id": sentence_id, "reason": "untranslated requires translation=null and a nonempty reason"})
                continue
            translations[sentence_id] = {"translation": None, "translation_text": None, "translation_tokenized": None, "status": "untranslated", "reason": str(entry["reason"]), "contract_fields": contract_fields, "updated_at": utc_now()}
            accepted += 1
            continue
        if not isinstance(target, str) or not target.strip():
            rejected.append({"sentence_id": sentence_id, "reason": "translated entries require a nonempty string translation; null is allowed only with status=untranslated"})
            continue
        source_counts = Counter(TOKEN_RE.findall(sentence["translation_input"]))
        target_counts = Counter(TOKEN_RE.findall(target))
        source_tokens = Counter(f"[[T{number}]]" for number in source_counts.elements())
        target_tokens = Counter(f"[[T{number}]]" for number in target_counts.elements())
        if source_tokens != target_tokens:
            rejected.append({"sentence_id": sentence_id, "reason": f"protected token mismatch: expected {dict(source_tokens)}, received {dict(target_tokens)}"})
            continue
        paragraph = paragraph_map[sentence["paragraph_id"]]
        try:
            if paragraph["tag"] == "pdf-block":
                restored = target
                translation_text = normalize_space(target)
            else:
                restored = validate_translation_markup(sentence, paragraph, target)
                translation_text = plain_from_markup(restored)
        except ValueError as exc:
            rejected.append({"sentence_id": sentence_id, "reason": str(exc)})
            continue
        translations[sentence_id] = {
            "translation": restored, "translation_text": translation_text,
            "translation_tokenized": target, "status": status,
            "reason": str(entry.get("reason") or ""), "note": str(entry.get("note") or ""),
            "contract_fields": contract_fields, "updated_at": utc_now(),
        }
        accepted += 1
    atomic_json(work / "translations.json", translations)
    changes = read_json(work / "changes.json", [])
    changes.append({"timestamp": utc_now(), "event": "apply", "batch_id": batch_id, "accepted": accepted, "rejected": len(rejected), "rejected_items": rejected})
    atomic_json(work / "changes.json", changes)
    atomic_json(work / "last_rejected.json", rejected)
    summary = write_outputs(work, output)
    print(json.dumps({"accepted": accepted, "rejected": rejected, "status": summary["status"], "translated_sentences": summary["audit"]["translated_sentences"], "expected_sentences": summary["audit"]["expected_sentences"], "errors": summary["audit"]["error_count"], "warnings": summary["audit"]["warning_count"]}, ensure_ascii=False, indent=2))
    return 2 if rejected else 0


def command_finalize(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    if args.overrides:
        overrides = read_json(Path(args.overrides))
        if not isinstance(overrides, dict):
            raise ValueError("overrides must be a JSON object")
        atomic_json(work / "result_overrides.json", overrides)
        changes = read_json(work / "changes.json", [])
        changes.append({"timestamp": utc_now(), "event": "contract_overrides", "path": str(args.overrides)})
        atomic_json(work / "changes.json", changes)
    summary = write_outputs(work, Path(args.output).resolve())
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def command_audit(args: argparse.Namespace) -> int:
    summary = write_outputs(Path(args.work).resolve(), Path(args.output).resolve())
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["audit"]["passed"] else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare = subparsers.add_parser("prepare", help="inventory source, initialize work state, and write a partial result")
    prepare.add_argument("--input", default="/input")
    prepare.add_argument("--work", default="/app/work")
    prepare.add_argument("--output", default="/app/output")
    prepare.add_argument("--source", help="explicit source path when input contains multiple papers")
    prepare.add_argument("--glossary", help="explicit JSON/CSV/TSV/Markdown glossary")
    prepare.add_argument("--scope", help="JSON file containing a selectors array")
    prepare.add_argument("--select", action="append", help="scope selector: all, main, id:g001, path:body/sec[1], section:Methods, kind:figure_caption, page:2-4; repeatable")
    prepare.add_argument("--pages", help="PDF page range, e.g. 2-4,7")
    prepare.add_argument("--target-language")
    prepare.set_defaults(function=command_prepare)
    next_parser = subparsers.add_parser("next", help="emit the next untranslated batch and save current_batch.json")
    next_parser.add_argument("--work", default="/app/work")
    next_parser.add_argument("--max-chars", type=int, default=10000)
    next_parser.set_defaults(function=command_next)
    apply_parser = subparsers.add_parser("apply", help="validate a translation patch and update all outputs")
    apply_parser.add_argument("--work", default="/app/work")
    apply_parser.add_argument("--output", default="/app/output")
    apply_parser.add_argument("--patch", required=True)
    apply_parser.set_defaults(function=command_apply)
    for name, function in (("finalize", command_finalize), ("audit", command_audit)):
        command = subparsers.add_parser(name, help="rebuild outputs and run all audits")
        command.add_argument("--work", default="/app/work")
        command.add_argument("--output", default="/app/output")
        if name == "finalize":
            command.add_argument("--overrides", help="JSON object with contract-specific answers or corrections")
        command.set_defaults(function=function)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return int(args.function(args))
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        if args.command == "prepare":
            # Replace the generic early scaffold with the concrete preparation
            # failure when the case/output paths themselves are still usable.
            try:
                case = read_json(Path(args.input).resolve() / "case.json", {})
                if not isinstance(case, dict):
                    case = {}
                emergency_scaffold(case, Path(args.output).resolve(), f"preparation failed: {exc}")
            except (ValueError, OSError, TypeError):
                pass
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
