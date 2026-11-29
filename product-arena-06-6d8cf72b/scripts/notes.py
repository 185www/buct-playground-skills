#!/usr/bin/env python3
"""Evidence-led, chapter-aligned literature notes.

Stdlib-only control plane. PDF extraction uses pdftotext when available and
optionally falls back to pypdf. No network access or prepared answers are used.
"""
from __future__ import annotations

import argparse
import copy
import csv
import datetime as dt
import hashlib
import json
from html.parser import HTMLParser
import re
import shutil
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

VERSION = "1.1.0-next.3"
INDEX_NAME = "source_index.json"
NOTES_NAME = "notes.json"
PATCH_NAME = "answer_patch.json"
SOURCE_EXTENSIONS = {".pdf", ".xml", ".html", ".htm", ".txt", ".md", ".csv"}
ROLES = {
    "research_question", "objective", "data", "method", "condition",
    "result", "conclusion", "limitation", "prerequisite", "conflict", "other",
}
INLINE_HEADING_PHRASE = (
    r"Abstract|Summary|Introduction|Background|Related Work|Our Contributions|Notation|Outline|"
    r"Setup|Materials and Methods|Experimental Section|Experimental Methods|Methodology|Methods|Method|"
    r"Results and Discussion|Results|Discussion|Conclusions|Conclusion|Limitations|Future Work|"
    r"Data Availability|Acknowledgements|Acknowledgments|References"
)
INLINE_HEADING_SPLIT = re.compile(
    rf"\s+(?=(?:{INLINE_HEADING_PHRASE})\s+(?:[A-Z(•]))"
)
INLINE_HEADING_PREFIX = re.compile(
    rf"^(?P<heading>{INLINE_HEADING_PHRASE})\s+(?P<body>[A-Z(•].*)$"
)
EXCLUDED_HEADINGS = re.compile(
    r"^(references?|bibliography|acknowledg(?:e)?ments?|funding|author contributions?|"
    r"conflicts? of interest|competing interests?|"
    r"参考文献|致谢|资金支持|作者贡献|利益冲突)$",
    re.I,
)
KNOWN_HEADINGS = re.compile(
    r"^(?:abstract|summary|introduction|background|related work|methods?|methodology|"
    r"materials? and methods?|experimental (?:section|methods?)|results?|"
    r"results? and discussion|discussion|conclusions?|limitations?|future work|"
    r"data availability|acknowledg(?:e)?ments?|references?|appendix(?: [a-z0-9]+)?|"
    r"supplementary (?:material|information)|"
    r"摘要|引言|背景|相关工作|材料与方法|方法|实验|结果|结果与讨论|讨论|结论|局限|参考文献|附录|补充材料)$",
    re.I,
)


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def write_json(path: Path, value: Any) -> None:
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def clean_text(text: str) -> str:
    return " ".join(text.replace("\x00", "").split())


def normalized(text: Any) -> str:
    value = unicodedata.normalize("NFKC", str(text or ""))
    value = value.replace("−", "-").replace("–", "-").replace("—", "-")
    value = value.replace("\u00ad", "")
    return " ".join(value.split()).casefold()


def empty_value(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def source_metadata() -> dict[str, Any]:
    return {
        "title": None, "authors": [], "doi": None, "journal": None,
        "year": None, "source_specific": {},
    }


def new_section(source: dict[str, Any], title: str, parent_id: str | None = None,
                xml_path: str | None = None) -> dict[str, Any]:
    section_id = f"{source['source_id']}-SEC{len(source['sections']) + 1:03d}"
    section = {
        "section_id": section_id,
        "parent_id": parent_id,
        "title": clean_text(title) or "Untitled section",
        "order": len(source["sections"]) + 1,
        "xml_path": xml_path,
        "pages": [],
        "block_ids": [],
    }
    source["sections"].append(section)
    return section


def add_block(source: dict[str, Any], section: dict[str, Any], text: str,
              kind: str = "paragraph", pdf_page: int | None = None,
              xml_path: str | None = None, **extra: Any) -> dict[str, Any] | None:
    text = clean_text(text)
    if not text:
        return None
    block_id = f"{source['source_id']}-B{len(source['blocks']) + 1:05d}"
    block = {
        "block_id": block_id,
        "source_id": source["source_id"],
        "section_id": section["section_id"],
        "kind": kind,
        "pdf_page": pdf_page,
        "xml_path": xml_path,
        "text": text,
    }
    if extra:
        block.update(extra)
    source["blocks"].append(block)
    section["block_ids"].append(block_id)
    if pdf_page is not None and pdf_page not in section["pages"]:
        section["pages"].append(pdf_page)
    return block


def heading_name(title: str) -> str:
    value = clean_text(title).strip().rstrip(":")
    return re.sub(r"^(?:\d+|[A-Z])(?:\.\d+){0,5}[.)]?\s+", "", value).strip()


def looks_like_heading(paragraph: str) -> tuple[bool, int]:
    value = clean_text(paragraph)
    if not value or len(value) > 150 or "\n" in paragraph.strip():
        return False, 1
    value = value.strip().rstrip(":")
    numbered = re.match(r"^((?:\d+|[A-Z])(?:\.\d+){0,5})[.)]?\s+(.+)$", value)
    if numbered:
        title = numbered.group(2).strip()
        if (len(re.findall(r"[A-Za-z]", title)) < 2
                or re.search(r"[=∑∫≈≤≥,;_{}α-ωΑ-Ω]", title)
                or (not re.search(r"[A-Z]", title) and not KNOWN_HEADINGS.match(title))):
            return False, 1
        return True, numbered.group(1).count(".") + 1
    if KNOWN_HEADINGS.match(value):
        return True, 1
    appendix = re.match(r"^(?:appendix|appendices)\s+([A-Z])(?:\.\d+)?\b", value, re.I)
    if appendix:
        return True, 1 + value.count(".")
    return False, 1


def plausible_appendix_heading(text: str) -> bool:
    value = clean_text(text)
    if re.match(r"^appendix\b", value, re.I):
        return True
    match = re.match(r"^[A-Z](?:\.\d+)*[.)]?\s+(.+)$", value)
    if not match:
        return False
    title = match.group(1).strip()
    return "." in value.split()[0] or len(title.split()) > 1 or bool(KNOWN_HEADINGS.match(title))


def short_title_fragment(text: str) -> bool:
    value = clean_text(text)
    if not value or len(value) > 100 or len(value.split()) > 12:
        return False
    if re.match(r"^(?:fig(?:ure)?|table)\b", value, re.I):
        return False
    if len(re.findall(r"[A-Za-z]", value)) < 2 or re.search(r"[=∑∫≈≤≥,;_{}α-ωΑ-Ω]", value):
        return False
    # Complete sentences, equations, and footnotes after a bare number are not headings.
    return not bool(re.search(r"[.!?](?:$|\s)", value))


def prepare_pdf_paragraphs(page_text: str) -> list[str]:
    raw = [item.strip() for item in re.split(r"\n\s*\n", page_text) if item.strip()]
    combined: list[str] = []
    index = 0
    while index < len(raw):
        number = clean_text(raw[index])
        has_title = index + 1 < len(raw) and short_title_fragment(raw[index + 1])
        if re.fullmatch(r"(?:\d+|[A-Z])(?:\.\d+){0,5}[.)]?", number) and has_title:
            combined.append(f"{number} {clean_text(raw[index + 1])}")
            index += 2
            continue
        trailing = re.search(r"\n((?:\d+|[A-Z])(?:\.\d+){0,5}[.)]?)\s*$", raw[index])
        if trailing and has_title:
            body = raw[index][:trailing.start()].strip()
            if body:
                combined.append(body)
            combined.append(f"{trailing.group(1)} {clean_text(raw[index + 1])}")
            index += 2
            continue
        combined.append(raw[index])
        index += 1
    prepared: list[str] = []
    for paragraph in combined:
        # Splitting only known title-case phrases avoids treating ordinary uses of
        # "results" or "methods" as headings. The original text is otherwise kept.
        for part in INLINE_HEADING_SPLIT.split(clean_text(paragraph)):
            match = INLINE_HEADING_PREFIX.match(part)
            if match:
                prepared.append(match.group("heading"))
                prepared.append(match.group("body"))
            elif part:
                prepared.append(part)
    return prepared


def pdf_pages_with_pdftotext(path: Path) -> tuple[list[str], dict[str, Any], list[str]]:
    issues: list[str] = []
    metadata = source_metadata()
    info_tool = shutil.which("pdfinfo")
    if info_tool:
        info = subprocess.run(
            [info_tool, str(path)], capture_output=True, text=True, timeout=45, check=False,
        )
        if info.returncode == 0:
            fields: dict[str, str] = {}
            for line in info.stdout.splitlines():
                if ":" in line:
                    key, value = line.split(":", 1)
                    fields[key.strip().lower()] = value.strip()
            metadata["title"] = fields.get("title") or None
            metadata["source_specific"]["pdf_author"] = fields.get("author") or None
            metadata["source_specific"]["pdf_pages"] = fields.get("pages")
        elif info.stderr:
            issues.append("pdfinfo: " + clean_text(info.stderr)[:300])
    tool = shutil.which("pdftotext")
    if not tool:
        raise FileNotFoundError("pdftotext")
    result = subprocess.run(
        [tool, "-enc", "UTF-8", str(path), "-"],
        capture_output=True, text=True, timeout=180, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("pdftotext: " + clean_text(result.stderr)[:400])
    pages = result.stdout.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return pages, metadata, issues


def pdf_pages_with_pypdf(path: Path) -> tuple[list[str], dict[str, Any], list[str]]:
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError as exc:
        raise RuntimeError("Neither pdftotext nor optional pypdf is usable") from exc
    issues: list[str] = []
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:
            raise RuntimeError("Encrypted PDF requires access credentials") from exc
    metadata = source_metadata()
    raw_meta = reader.metadata or {}
    metadata["title"] = clean_text(str(raw_meta.get("/Title") or "")) or None
    metadata["source_specific"]["pdf_author"] = clean_text(str(raw_meta.get("/Author") or "")) or None
    pages = []
    for index, page in enumerate(reader.pages, 1):
        try:
            pages.append(page.extract_text() or "")
        except Exception as exc:
            pages.append("")
            issues.append(f"page {index} extraction failed: {type(exc).__name__}")
    return pages, metadata, issues


def parse_pdf(source: dict[str, Any], path: Path) -> None:
    errors = []
    try:
        pages, metadata, issues = pdf_pages_with_pdftotext(path)
    except Exception as first_error:
        errors.append(str(first_error))
        try:
            pages, metadata, issues = pdf_pages_with_pypdf(path)
            issues.append("Used optional pypdf fallback")
        except Exception as second_error:
            source["status"] = "failed"
            source["issues"].extend(errors + [str(second_error)])
            return
    source["metadata"] = metadata
    source["issues"].extend(issues)
    source["page_count"] = len(pages)
    front = new_section(source, "Front matter")
    current = front
    section_stack: list[tuple[int, dict[str, Any]]] = []
    low_text_pages = []
    for page_number, page_text in enumerate(pages, 1):
        if len(clean_text(page_text)) < 20:
            low_text_pages.append(page_number)
        paragraphs = prepare_pdf_paragraphs(page_text)
        for raw_paragraph in paragraphs:
            raw_paragraph = raw_paragraph.strip()
            if not raw_paragraph:
                continue
            is_heading, level = looks_like_heading(raw_paragraph)
            reference_mode = bool(re.match(r"^(?:references?|bibliography)$",
                                           heading_name(current["title"]), re.I))
            new_named_major = bool(KNOWN_HEADINGS.match(heading_name(raw_paragraph)))
            if (is_heading and reference_mode and not plausible_appendix_heading(raw_paragraph)
                    and not new_named_major):
                # Numbered bibliography entries are evidence blocks, not new research sections.
                is_heading = False
            if is_heading:
                title = clean_text(raw_paragraph)
                while section_stack and section_stack[-1][0] >= level:
                    section_stack.pop()
                parent = section_stack[-1][1]["section_id"] if section_stack else None
                current = new_section(source, title, parent)
                section_stack.append((level, current))
                continue
            text = clean_text(raw_paragraph)
            kind = "paragraph"
            if re.match(r"^(?:fig(?:ure)?\.?|fig\.)\s*[S]?\d+", text, re.I):
                kind = "figure_caption"
            elif re.match(r"^table\s*[S]?\d+", text, re.I):
                kind = "table_caption"
            add_block(source, current, text, kind=kind, pdf_page=page_number)
    if low_text_pages:
        source["issues"].append({
            "type": "low_text_or_scanned_pages", "pages": low_text_pages,
            "action": "Render these pages; use OCR only when available and inspect the image.",
        })
        source["status"] = "partial"
    if not source["blocks"]:
        source["status"] = "failed"
        source["issues"].append("No usable text blocks; scanned, encrypted, or unsupported PDF")


def xml_paths(root: ET.Element) -> dict[int, str]:
    paths: dict[int, str] = {}

    def visit(element: ET.Element, path: str) -> None:
        paths[id(element)] = path
        counts: dict[str, int] = {}
        for child in list(element):
            name = local_name(child.tag)
            counts[name] = counts.get(name, 0) + 1
            visit(child, f"{path}/{name}[{counts[name]}]")

    visit(root, f"{local_name(root.tag)}[1]")
    return paths


def element_text(element: ET.Element) -> str:
    return clean_text("".join(element.itertext()))


def parse_xml_metadata(root: ET.Element) -> dict[str, Any]:
    metadata = source_metadata()
    title = root.find(".//{*}article-meta//{*}article-title")
    if title is None:
        title = root.find(".//{*}article-meta//{*}title")
    if title is None:
        title = root.find(".//{*}front//{*}title")
    metadata["title"] = element_text(title) if title is not None else None
    for element in root.findall(".//{*}article-id"):
        if element.attrib.get("pub-id-type", "").lower() == "doi":
            metadata["doi"] = element_text(element)
            break
    journal = root.find(".//{*}journal-title")
    metadata["journal"] = element_text(journal) if journal is not None else None
    year = root.find(".//{*}pub-date/{*}year")
    metadata["year"] = element_text(year) if year is not None else None
    authors = []
    for contrib in root.findall(".//{*}article-meta//{*}contrib"):
        contrib_type = contrib.attrib.get("contrib-type", "author").lower()
        role = element_text(contrib.find("{*}role")) if contrib.find("{*}role") is not None else ""
        if contrib_type != "author" or "editor" in role.lower():
            continue
        collab = contrib.find("{*}collab")
        surname = contrib.find("{*}name/{*}surname")
        given = contrib.find("{*}name/{*}given-names")
        if collab is not None:
            name = element_text(collab)
        else:
            name = clean_text(" ".join(filter(None, [
                element_text(given) if given is not None else "",
                element_text(surname) if surname is not None else "",
            ])))
        if name:
            authors.append(name)
    metadata["authors"] = authors
    return metadata


def parse_xml(source: dict[str, Any], path: Path) -> None:
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        source["status"] = "failed"
        source["issues"].append(f"XML parse failed: {exc}")
        return
    paths = xml_paths(root)
    source["metadata"] = parse_xml_metadata(root)
    source["metadata"]["source_specific"]["xml_root"] = local_name(root.tag)

    def process_table(table: ET.Element, section: dict[str, Any]) -> None:
        label_node = table.find("{*}label")
        label = element_text(label_node) if label_node is not None else "Table"
        caption = table.find("{*}caption")
        if caption is not None:
            add_block(source, section, f"{label}. {element_text(caption)}", kind="table_caption",
                      xml_path=paths.get(id(caption)), table_label=label)
        rows = table.findall(".//{*}tr")
        header_rows: list[list[str]] = []
        for row in rows:
            cells = row.findall("{*}th")
            if cells and len(cells) == len(list(row)):
                header_rows.append([element_text(cell) for cell in cells])
            else:
                break
        headers: dict[int, str] = {}
        for header_row in header_rows:
            for column, value in enumerate(header_row, 1):
                if value:
                    headers[column] = clean_text(" ".join(filter(None, [headers.get(column, ""), value])))
        for row_index, row in enumerate(rows, 1):
            cell_nodes = [child for child in list(row) if local_name(child.tag) in {"th", "td"}]
            cells = [element_text(cell) for cell in cell_nodes]
            fragments = []
            for column_index, value in enumerate(cells, 1):
                header = headers.get(column_index)
                prefix = f"r{row_index}c{column_index}"
                if header:
                    prefix += f" ({header})"
                fragments.append(f"{prefix}={value}")
            add_block(source, section, f"{label} | row {row_index} | " + " | ".join(fragments),
                      kind="table_row", xml_path=paths.get(id(row)), table_label=label,
                      row_index=row_index, cells=cells,
                      column_headers=[headers.get(i) for i in range(1, len(cells) + 1)])

    def process_container(element: ET.Element, section: dict[str, Any]) -> None:
        for child in list(element):
            name = local_name(child.tag)
            if name in {"sec", "app"}:
                title_node = child.find("{*}title")
                title = element_text(title_node) if title_node is not None else "Untitled section"
                child_section = new_section(source, title, section["section_id"], paths.get(id(child)))
                process_container(child, child_section)
            elif name == "p":
                add_block(source, section, element_text(child), xml_path=paths.get(id(child)))
            elif name in {"fig", "figure"}:
                label_node = child.find("{*}label")
                label = element_text(label_node) if label_node is not None else "Figure"
                caption = child.find("{*}caption")
                caption_text = element_text(caption) if caption is not None else element_text(child)
                add_block(source, section, f"{label}. {caption_text}", kind="figure_caption",
                          xml_path=paths.get(id(caption if caption is not None else child)), figure_label=label)
            elif name in {"table-wrap", "table"}:
                process_table(child, section)
            elif name in {"disp-formula", "inline-formula"}:
                add_block(source, section, element_text(child), kind="formula",
                          xml_path=paths.get(id(child)))
            elif name in {"list", "boxed-text", "statement", "supplementary-material"}:
                add_block(source, section, element_text(child), kind=name,
                          xml_path=paths.get(id(child)))

    abstract = root.find(".//{*}abstract")
    if abstract is not None:
        section = new_section(source, "Abstract", xml_path=paths.get(id(abstract)))
        process_container(abstract, section)
        if not section["block_ids"]:
            add_block(source, section, element_text(abstract), xml_path=paths.get(id(abstract)))
    body = root.find(".//{*}body")
    if body is not None:
        body_section: dict[str, Any] | None = None
        for child in list(body):
            if local_name(child.tag) == "sec":
                body_section = None
                title_node = child.find("{*}title")
                title = element_text(title_node) if title_node is not None else "Untitled section"
                section = new_section(source, title, xml_path=paths.get(id(child)))
                process_container(child, section)
            else:
                if body_section is None:
                    body_section = new_section(source, "Body", xml_path=paths.get(id(body)))
                wrapper = ET.Element("wrapper")
                wrapper.append(child)
                process_container(wrapper, body_section)
    else:
        section = new_section(source, "Document", xml_path=paths.get(id(root)))
        paragraphs = [e for e in root.iter() if local_name(e.tag) in {"p", "paragraph"}]
        for paragraph in paragraphs:
            add_block(source, section, element_text(paragraph), xml_path=paths.get(id(paragraph)))
    back = root.find(".//{*}back")
    if back is not None:
        for child in list(back):
            name = local_name(child.tag)
            if name in {"ack", "notes", "app-group", "app", "ref-list"}:
                title_node = child.find("{*}title")
                default = {"ack": "Acknowledgements", "app": "Appendix", "ref-list": "References"}.get(name, name)
                title = element_text(title_node) if title_node is not None else default
                section = new_section(source, title, xml_path=paths.get(id(child)))
                if name == "ref-list":
                    for reference in child.findall("{*}ref"):
                        add_block(source, section, element_text(reference), kind="reference",
                                  xml_path=paths.get(id(reference)))
                else:
                    section_count_before = len(source["sections"])
                    process_container(child, section)
                    # Child sec/app elements own their text. Do not also concatenate
                    # all descendants into a synthetic parent block; that duplicates
                    # evidence and can create an oversized, glued reading unit.
                    if not section["block_ids"] and len(source["sections"]) == section_count_before:
                        add_block(source, section, element_text(child), xml_path=paths.get(id(child)))
    if not source["blocks"]:
        source["status"] = "failed"
        source["issues"].append("XML contained no readable paragraph, caption, table, or formula blocks")


class ArticleHTMLText(HTMLParser):
    """Small standards-based HTML-to-paragraph adapter; publisher XML remains preferable."""

    BLOCKS = {"p", "div", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6",
              "li", "tr", "table", "figure", "figcaption", "blockquote", "title"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.suppressed = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self.suppressed += 1
        elif tag in self.BLOCKS or tag == "br":
            self.parts.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self.suppressed:
            self.suppressed -= 1
        elif tag in self.BLOCKS:
            self.parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        if not self.suppressed:
            self.parts.append(data)

    def text(self) -> str:
        return "".join(self.parts)


def parse_delimited_text(source: dict[str, Any], path: Path) -> None:
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() in {".html", ".htm"}:
        parser = ArticleHTMLText()
        parser.feed(text)
        text = parser.text()
    if path.suffix.lower() == ".csv":
        section = new_section(source, path.stem)
        rows = list(csv.reader(text.splitlines()))
        headers = rows[0] if rows else []
        for row_index, row in enumerate(rows[1:], 2):
            values = [f"r{row_index}c{i} ({headers[i-1] if i <= len(headers) else ''})={v}"
                      for i, v in enumerate(row, 1)]
            add_block(source, section, " | ".join(values), kind="table_row",
                      row_index=row_index, cells=row, column_headers=headers)
        return
    section = new_section(source, "Front matter")
    stack: list[tuple[int, dict[str, Any]]] = []
    for paragraph in re.split(r"\n\s*\n", text):
        raw = paragraph.strip()
        if not raw:
            continue
        markdown = re.match(r"^(#{1,6})\s+(.+)$", raw)
        is_heading, level = looks_like_heading(raw)
        if markdown:
            is_heading, level = True, len(markdown.group(1))
            raw = markdown.group(2)
        if is_heading:
            while stack and stack[-1][0] >= level:
                stack.pop()
            parent = stack[-1][1]["section_id"] if stack else None
            section = new_section(source, clean_text(raw), parent)
            stack.append((level, section))
        else:
            add_block(source, section, raw)


def discover_sources(input_root: Path) -> list[Path]:
    candidates = []
    for path in sorted(input_root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SOURCE_EXTENSIONS:
            continue
        if path.name.lower() in {"task.md", "instruction.md", "readme.md"}:
            continue
        candidates.append(path)
    return candidates


def output_contract(case: dict[str, Any]) -> Any:
    value = case.get("output_contract", case.get("outputContract"))
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def contract_fields(contract: Any) -> list[tuple[str, Any]]:
    if isinstance(contract, list):
        fields = []
        for item in contract:
            if isinstance(item, str):
                fields.append((item, {}))
            elif isinstance(item, dict):
                name = next((item.get(key) for key in ("name", "key", "field", "id") if item.get(key)), None)
                if name:
                    fields.append((str(name), item))
        return fields
    if not isinstance(contract, dict):
        return []
    if isinstance(contract.get("properties"), dict):
        return [(str(key), value) for key, value in contract["properties"].items()]
    if isinstance(contract.get("fields"), dict):
        return [(str(key), value) for key, value in contract["fields"].items()]
    if isinstance(contract.get("fields"), list):
        return contract_fields(contract["fields"])
    schema_keys = {"title", "description", "type", "required", "additionalProperties", "$schema"}
    if isinstance(contract.get("type"), (str, list)) and set(contract).issubset(schema_keys):
        return []
    # A bare mapping is a field map, so a scientific output field may itself be
    # named "title", "description", "type", or "required".
    return [(str(key), value) for key, value in contract.items() if key != "$schema"]


def project_root_contract(result: dict[str, Any], contract: Any) -> dict[str, Any]:
    """Honor a closed root schema for both partial and final result projections."""
    if (isinstance(contract, dict) and isinstance(contract.get("properties"), dict)
            and contract.get("additionalProperties") is False):
        allowed = set(contract["properties"])
        return {key: value for key, value in result.items() if key in allowed}
    return result


def contract_field_required(contract: Any, name: str, spec: Any) -> bool:
    if isinstance(spec, dict) and (spec.get("required") is False or spec.get("optional") is True):
        return False
    if isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
        required = contract.get("required")
        if isinstance(required, list):
            return name in required
    # A field explicitly present in a task output contract is required unless
    # its field specification or JSON Schema says otherwise.
    return True


def empty_for_spec(spec: Any) -> Any:
    if isinstance(spec, dict) and "default" in spec:
        return copy.deepcopy(spec["default"])
    spec_type = spec.get("type") if isinstance(spec, dict) else None
    if spec_type == "array":
        return []
    if spec_type == "object":
        return {}
    return None


def declared_types(spec: Any) -> set[str]:
    if not isinstance(spec, dict):
        return set()
    value = spec.get("type")
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        return {item for item in value if isinstance(item, str)}
    return set()


def matches_declared_type(value: Any, type_name: str) -> bool:
    return {
        "object": lambda: isinstance(value, dict),
        "array": lambda: isinstance(value, list),
        "string": lambda: isinstance(value, str),
        "number": lambda: isinstance(value, (int, float)) and not isinstance(value, bool),
        "integer": lambda: isinstance(value, int) and not isinstance(value, bool),
        "boolean": lambda: isinstance(value, bool),
        "null": lambda: value is None,
    }.get(type_name, lambda: True)()


def fit_declared_type(value: Any, spec: Any) -> Any:
    """Adapt runtime metadata containers without changing their scientific content."""
    types = declared_types(spec)
    if not types or any(matches_declared_type(value, item) for item in types):
        return value
    if "object" in types and isinstance(value, list):
        return {"items": value}
    if "array" in types and isinstance(value, dict):
        return [value]
    if "string" in types and isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def validate_value_spec(value: Any, spec: Any, path: str, limit: list[int] | None = None) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    if not isinstance(spec, dict) or value is None:
        return findings
    types = declared_types(spec)
    if types and not any(matches_declared_type(value, item) for item in types):
        return [{"code": "contract_type_mismatch", "severity": "error", "path": path,
                 "expected": sorted(types), "actual": type(value).__name__}]
    if isinstance(value, dict) and isinstance(spec.get("properties"), dict):
        for required in spec.get("required", []):
            if required not in value or empty_value(value.get(required)):
                findings.append({"code": "missing_nested_required_field", "severity": "error",
                                 "path": f"{path}.{required}"})
        for key, child_spec in spec["properties"].items():
            if key in value:
                findings.extend(validate_value_spec(value[key], child_spec, f"{path}.{key}", limit))
    if isinstance(value, list) and isinstance(spec.get("items"), dict):
        for index, item in enumerate(value):
            if limit is not None and index >= 20:
                findings.append({"code": "nested_type_check_truncated", "severity": "warning",
                                 "path": path, "checked_items": 20})
                break
            findings.extend(validate_value_spec(item, spec["items"], f"{path}[{index}]", limit))
    return findings


def initial_questions(case: dict[str, Any]) -> list[dict[str, Any]]:
    raw = case.get("questions", case.get("question_list"))
    if raw is None and isinstance(case.get("question"), str):
        raw = [case["question"]]
    if raw is None and isinstance(case.get("task"), str):
        raw = [case["task"]]
    if raw is None:
        raw = []
    if isinstance(raw, str):
        raw = [raw]
    questions = []
    for index, item in enumerate(raw, 1):
        if isinstance(item, dict):
            question = item.get("question", item.get("text", item.get("task", "")))
            question_id = str(item.get("question_id", item.get("id", f"Q{index:03d}")))
        else:
            question, question_id = str(item), f"Q{index:03d}"
        questions.append({
            "question_id": question_id, "question": question, "answer": None,
            "claim_ids": [], "evidence": [], "status": "not_answered", "uncertainty": None,
        })
    return questions


def make_notes(index: dict[str, Any]) -> dict[str, Any]:
    cards = []
    section_notes = []
    for source in index["sources"]:
        cards.append({"source_id": source["source_id"], "scope": None,
                      "bibliography_overrides": {}, "bibliography_evidence": []})
        for section in source["sections"]:
            excluded = bool(EXCLUDED_HEADINGS.match(heading_name(section["title"])))
            section_notes.append({
                "source_id": source["source_id"], "section_id": section["section_id"],
                "claim_ids": [], "summary": None, "transition_from_previous": None,
                "status": "excluded" if excluded else "not_read",
                "exclusion_reason": "Bibliographic/administrative section; not part of the research argument" if excluded else None,
            })
    return {
        "schema_version": "evidence-led-notes/v1",
        "case_id": index["case_id"],
        "status": "partial",
        "primary_source_id": cards[0]["source_id"] if len(cards) == 1 else None,
        "paper_cards": cards,
        "section_notes": section_notes,
        "claims": [],
        "concepts": [],
        "question_answers": initial_questions(index.get("case", {})),
        "conflicts": [],
        "unreported": [],
        "uncertainty": [],
        "change_records": [{
            "timestamp": utc_now(), "action": "initialize",
            "detail": "Created source-derived chapter checklist and honest partial draft; no claims inferred yet.",
        }],
    }


def usable_sources(index: dict[str, Any]) -> list[dict[str, Any]]:
    return [source for source in index.get("sources", [])
            if source.get("status") != "failed" and source.get("blocks")]


def skeleton_result(index: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, spec in contract_fields(index.get("output_contract")):
        result[name] = empty_for_spec(spec)
    result.update({
        "case_id": index["case_id"], "status": "partial" if usable_sources(index) else "failed",
        "sources": source_views(index),
        "uncertainty": extraction_uncertainties(index),
        "change_records": [{
            "timestamp": utc_now(), "action": "initialize_result",
            "detail": "Saved initial result with source-derived status before interpretation; fields await reading.",
        }],
    })
    if not contract_fields(index.get("output_contract")):
        result["structured_notes"] = None
    return project_root_contract(result, index.get("output_contract"))


def source_views(index: dict[str, Any]) -> list[dict[str, Any]]:
    return [{
        "source_id": source["source_id"], "path": source["path"], "sha256": source["sha256"],
        "metadata": source["metadata"], "parse_status": source["status"],
        "page_count": source.get("page_count"), "block_count": len(source["blocks"]),
        "section_count": len(source["sections"]), "issues": source["issues"],
    } for source in index["sources"]]


def extraction_uncertainties(index: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"type": "extraction", "source_id": source["source_id"], "issue": issue}
            for source in index["sources"] for issue in source["issues"]]


def command_init(args: argparse.Namespace) -> None:
    input_root = Path(args.input).resolve()
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    if (work / INDEX_NAME).exists() and not args.force:
        raise RuntimeError(f"{work / INDEX_NAME} exists; use a new work directory or explicitly pass --force")
    case_path = input_root / "case.json"
    case = read_json(case_path, {})
    if not isinstance(case, dict):
        raise RuntimeError("/input/case.json must contain a JSON object")
    case_id = case.get("case_id", case.get("id"))
    index: dict[str, Any] = {
        "schema_version": "evidence-led-source-index/v1", "tool_version": VERSION,
        "created_at": utc_now(), "case_id": case_id, "case": case,
        "output_contract": output_contract(case), "input_root": str(input_root), "sources": [],
        "issues": [],
    }
    if case_id is None:
        index["issues"].append("case_id is absent from case.json")
    for path in discover_sources(input_root):
        source_id = f"S{len(index['sources']) + 1:03d}"
        source: dict[str, Any] = {
            "source_id": source_id, "path": str(path), "name": path.name,
            "sha256": sha256_file(path), "status": "success", "issues": [],
            "metadata": source_metadata(), "sections": [], "blocks": [],
        }
        index["sources"].append(source)
        suffix = path.suffix.lower()
        try:
            if suffix == ".pdf":
                parse_pdf(source, path)
            elif suffix == ".xml":
                parse_xml(source, path)
            else:
                parse_delimited_text(source, path)
        except Exception as exc:
            source["status"] = "failed"
            source["issues"].append(f"{type(exc).__name__}: {exc}")
    if not index["sources"]:
        index["issues"].append("No supported scientific source files found under the input directory")
    notes = make_notes(index)
    initial_status = "partial" if usable_sources(index) else "failed"
    initial_result = skeleton_result(index)
    initial_findings = validate_notes(index, notes)
    write_json(work / INDEX_NAME, index)
    write_json(work / NOTES_NAME, notes)
    write_json(work / PATCH_NAME, {})
    write_json(output / "result.json", initial_result)
    write_json(output / "validation.json", {
        "schema_version": "evidence-led-validation/v1", "timestamp": utc_now(),
        "status": initial_status,
        "errors": sum(f.get("severity") == "error" for f in initial_findings),
        "warnings": sum(f.get("severity") == "warning" for f in initial_findings),
        "findings": initial_findings,
        "scope_note": "Initialization checks only; interpretation has not yet been validated.",
    })
    atomic_text(output / "notes.md", "# Partial literature notes\n\nSource indexing is complete; interpretation is not yet complete.\n")
    print(json.dumps({
        "status": "initialized", "case_id": case_id, "sources": len(index["sources"]),
        "sections": sum(len(s["sections"]) for s in index["sources"]),
        "blocks": sum(len(s["blocks"]) for s in index["sources"]),
        "work": str(work), "output": str(output), "issues": index["issues"],
    }, ensure_ascii=False, indent=2))


def load_index(work: Path) -> dict[str, Any]:
    index = read_json(work / INDEX_NAME)
    if not isinstance(index, dict):
        raise RuntimeError(f"Missing {work / INDEX_NAME}; run init first")
    return index


def compact_block(block: dict[str, Any], full: bool = True) -> dict[str, Any]:
    keys = ["block_id", "source_id", "section_id", "kind", "pdf_page", "xml_path",
            "figure_label", "table_label", "row_index", "column_headers", "cells", "text"]
    return {key: copy.deepcopy(block[key]) for key in keys if key in block and (full or key != "text")}


def command_outline(args: argparse.Namespace) -> None:
    index = load_index(Path(args.work).resolve())
    if args.after_section and not args.source:
        raise RuntimeError("--after-section requires --source")
    sources = []
    for source in index["sources"]:
        if args.source and source["source_id"] != args.source:
            continue
        section_items = [{key: section[key] for key in
                          ("section_id", "parent_id", "title", "order", "pages", "xml_path")}
                         | {"block_count": len(section["block_ids"])}
                         for section in source["sections"]]
        total_sections = len(section_items)
        if args.after_section:
            ids = [section["section_id"] for section in section_items]
            if args.after_section not in ids:
                raise RuntimeError(f"Unknown --after-section: {args.after_section}")
            section_items = section_items[ids.index(args.after_section) + 1:]
        sources.append({
            "source_id": source["source_id"], "name": source["name"], "status": source["status"],
            "metadata": source["metadata"], "page_count": source.get("page_count"),
            "issues": source["issues"], "section_count": total_sections,
            "sections_returned": len(section_items), "sections": section_items, "next_section_id": None,
        })
    if args.source and not sources:
        raise RuntimeError(f"Unknown source_id: {args.source}")
    payload = {"case_id": index["case_id"], "output_contract": index.get("output_contract"),
               "issues": index["issues"], "sources": sources, "truncated": False}
    limit = max(2000, args.max_chars)
    while len(json.dumps(payload, ensure_ascii=False)) > limit:
        candidates = [source for source in sources if source["sections"]]
        if not candidates:
            payload["size_warning"] = "Metadata alone exceeds the requested bound; inspect case.json directly"
            break
        largest = max(candidates, key=lambda source: len(source["sections"]))
        omitted = largest["sections"].pop()
        largest["next_section_id"] = omitted["section_id"]
        largest["sections_returned"] -= 1
        payload["truncated"] = True
        last_returned = largest["sections"][-1]["section_id"] if largest["sections"] else None
        payload["continuation"] = (f"Rerun with --source {largest['source_id']} --after-section {last_returned}"
                                   if last_returned else "Increase --max-chars; no section fit alongside the metadata")
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def command_read(args: argparse.Namespace) -> None:
    index = load_index(Path(args.work).resolve())
    source = next((s for s in index["sources"] if s["source_id"] == args.source), None)
    if source is None:
        raise RuntimeError(f"Unknown source_id: {args.source}")
    if args.char_offset < 0:
        raise RuntimeError("--char-offset must be nonnegative")
    blocks = source["blocks"]
    if args.block:
        blocks = [b for b in blocks if b["block_id"] == args.block]
    elif args.section:
        blocks = [b for b in blocks if b["section_id"] == args.section]
    elif args.page is not None:
        blocks = [b for b in blocks if b.get("pdf_page") == args.page]
    if args.after:
        ids = [b["block_id"] for b in source["blocks"]]
        if args.after not in ids:
            raise RuntimeError(f"Unknown --after block: {args.after}")
        after_index = ids.index(args.after)
        allowed = {b["block_id"] for b in source["blocks"][after_index + 1:]}
        blocks = [b for b in blocks if b["block_id"] in allowed]
    selected = []
    used = 0
    truncated = False
    next_char = None
    continuation_block = None
    limit = max(600, args.max_chars)
    for block in blocks:
        start = args.char_offset if not selected else 0
        if start > len(block["text"]):
            raise RuntimeError("--char-offset is beyond the end of the block")
        item = compact_block(block)
        item["text"] = block["text"][start:]
        if start:
            item["char_offset"] = start
        size = len(json.dumps(item, ensure_ascii=False))
        if selected and used + size > limit:
            truncated = True
            continuation_block = block["block_id"]
            break
        if not selected and size > limit:
            end = min(len(block["text"]), start + max(100, limit - 600))
            item["text"] = block["text"][start:end]
            item["text_truncated"] = end < len(block["text"])
            item["char_offset"] = start
            selected.append(item)
            truncated = True
            continuation_block = block["block_id"]
            if end < len(block["text"]):
                next_char = end
            break
        selected.append(item)
        used += size
    next_block = None
    if truncated and selected and next_char is None:
        last_id = selected[-1]["block_id"]
        ids = [b["block_id"] for b in blocks]
        position = ids.index(last_id)
        if position + 1 < len(ids):
            next_block = ids[position + 1]
    continuation = None
    hint = None
    if next_char is not None:
        continuation = {"block_id": continuation_block, "char_offset": next_char}
        hint = f"Repeat with --block {continuation_block} --char-offset {next_char}"
    elif next_block:
        hint = f"Pass --after {selected[-1]['block_id']} to continue with {next_block}"
    print(json.dumps({"items": selected, "returned": len(selected), "total_matching": len(blocks),
                      "next_block_id": next_block, "continuation": continuation, "hint": hint},
                     ensure_ascii=False, indent=2))


def command_search(args: argparse.Namespace) -> None:
    index = load_index(Path(args.work).resolve())
    needle = normalized(args.query)
    if not needle:
        raise RuntimeError("Query must not be empty")
    matches = []
    used = 0
    for source in index["sources"]:
        if args.source and source["source_id"] != args.source:
            continue
        for block in source["blocks"]:
            haystack = normalized(block["text"])
            position = haystack.find(needle)
            if position < 0:
                continue
            # Search on normalized text, but return the untouched source text for quoting.
            raw_text = block["text"]
            approximate = int(position * len(raw_text) / max(1, len(haystack)))
            start = max(0, approximate - args.context // 2)
            end = min(len(raw_text), start + args.context)
            item = compact_block(block, full=False)
            item["matched_excerpt"] = raw_text[start:end]
            item["quote_instruction"] = "Read the full block before copying a verbatim quote"
            size = len(json.dumps(item, ensure_ascii=False))
            if matches and used + size > args.max_chars:
                break
            matches.append(item)
            used += size
            if len(matches) >= args.limit:
                break
        if len(matches) >= args.limit or used > args.max_chars:
            break
    print(json.dumps({"query": args.query, "returned": len(matches), "items": matches},
                     ensure_ascii=False, indent=2))


def render_pdf_page(source: dict[str, Any], page: int, work: Path, dpi: int) -> Path:
    tool = shutil.which("pdftoppm")
    if not tool:
        raise RuntimeError("pdftoppm is unavailable; use the runtime PDF-render tool instead")
    target_dir = work / "rendered"
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = target_dir / f"{source['source_id']}-p{page:04d}"
    result = subprocess.run([tool, "-f", str(page), "-l", str(page), "-r", str(dpi),
                             "-png", "-singlefile", source["path"], str(stem)],
                            capture_output=True, text=True, timeout=120, check=False)
    target = stem.with_suffix(".png")
    if result.returncode != 0 or not target.exists():
        raise RuntimeError("PDF render failed: " + clean_text(result.stderr)[:400])
    return target


def command_render(args: argparse.Namespace) -> None:
    work = Path(args.work).resolve()
    index = load_index(work)
    source = next((s for s in index["sources"] if s["source_id"] == args.source), None)
    if source is None or Path(source["path"]).suffix.lower() != ".pdf":
        raise RuntimeError("render requires a valid PDF source_id")
    if args.page < 1 or (source.get("page_count") and args.page > source["page_count"]):
        raise RuntimeError("Requested page is outside the PDF")
    target = render_pdf_page(source, args.page, work, args.dpi)
    print(json.dumps({"status": "rendered", "source_id": args.source, "pdf_page": args.page,
                      "image": str(target)}, ensure_ascii=False, indent=2))


def command_ocr(args: argparse.Namespace) -> None:
    work = Path(args.work).resolve()
    index_path = work / INDEX_NAME
    index = load_index(work)
    source = next((s for s in index["sources"] if s["source_id"] == args.source), None)
    if source is None or Path(source["path"]).suffix.lower() != ".pdf":
        raise RuntimeError("ocr requires a valid PDF source_id")
    if not shutil.which("tesseract"):
        print(json.dumps({"status": "unavailable", "reason": "tesseract is not installed",
                          "action": "Use the provided OCR tool or inspect the rendered page; retain partial status."},
                         ensure_ascii=False, indent=2))
        return
    image = render_pdf_page(source, args.page, work, args.dpi)
    result = subprocess.run(["tesseract", str(image), "stdout", "-l", args.language],
                            capture_output=True, text=True, timeout=120, check=False)
    if result.returncode != 0:
        raise RuntimeError("OCR failed: " + clean_text(result.stderr)[:400])
    text = clean_text(result.stdout)
    if not text:
        raise RuntimeError("OCR returned no text; inspect the rendered page manually")
    candidates = [s for s in source["sections"] if args.page in s["pages"]]
    if args.section:
        section = next((s for s in source["sections"] if s["section_id"] == args.section), None)
        if section is None:
            raise RuntimeError("Unknown OCR --section for this source")
    elif len(candidates) == 1:
        section = candidates[0]
    elif not candidates and len(source["sections"]) == 1:
        section = source["sections"][0]
    else:
        raise RuntimeError("OCR page spans multiple or unassigned sections; pass --section explicitly and use only verified passages")
    block = add_block(source, section, text, kind="ocr", pdf_page=args.page,
                      ocr_engine="tesseract", ocr_language=args.language)
    source["status"] = "partial"
    source["issues"].append({"type": "ocr_added", "page": args.page,
                             "warning": "OCR text requires visual verification of symbols and numbers"})
    write_json(index_path, index)
    print(json.dumps({"status": "ocr_added", "block": compact_block(block),
                      "warning": "Verify OCR symbols and numbers against the rendered image"},
                     ensure_ascii=False, indent=2))


def claim_view(claim: dict[str, Any], block_map: dict[str, Any] | None = None) -> dict[str, Any]:
    view = {key: copy.deepcopy(claim.get(key)) for key in
            ("claim_id", "source_id", "section_id", "roles", "text", "conditions",
             "basis", "parameters", "evidence", "search_terms") if key in claim}
    if block_map is not None:
        enriched = []
        raw_evidence = claim.get("evidence", []) if isinstance(claim.get("evidence", []), list) else []
        for evidence in raw_evidence:
            if not isinstance(evidence, dict):
                enriched.append(copy.deepcopy(evidence))
                continue
            item = copy.deepcopy(evidence)
            block = block_map.get(item.get("block_id"))
            if block:
                for key in ("source_id", "section_id", "pdf_page", "xml_path", "row_index",
                            "table_label", "figure_label"):
                    if key not in item and block.get(key) is not None:
                        item[key] = copy.deepcopy(block[key])
            enriched.append(item)
        view["evidence"] = enriched
    return view


def canonical_views(index: dict[str, Any], notes: dict[str, Any]) -> dict[str, Any]:
    block_map = {b["block_id"]: b for s in index["sources"] for b in s["blocks"]}
    claims = [c for c in notes.get("claims", []) if isinstance(c, dict)] if isinstance(notes.get("claims", []), list) else []
    projected_claims = [claim_view(c, block_map) for c in claims]
    claim_map = {claim.get("claim_id"): claim for claim in projected_claims
                 if isinstance(claim.get("claim_id"), str) and claim.get("claim_id")}
    cards = []
    raw_cards = notes.get("paper_cards", []) if isinstance(notes.get("paper_cards", []), list) else []
    for card in raw_cards:
        if not isinstance(card, dict):
            continue
        source_id = card.get("source_id")
        source = next((s for s in index["sources"] if s["source_id"] == source_id), None)
        related = [c for c in projected_claims if c.get("source_id") == source_id]
        bibliography = copy.deepcopy(source["metadata"]) if source else source_metadata()
        overrides = card.get("bibliography_overrides", {})
        if isinstance(overrides, dict):
            for key in ("title", "authors", "doi", "journal", "year"):
                if key in overrides and not empty_value(overrides[key]):
                    bibliography[key] = copy.deepcopy(overrides[key])
        view = {
            "source_id": source_id, "bibliography": bibliography,
            "bibliography_evidence": claim_view({"evidence": card.get("bibliography_evidence", []) if isinstance(card.get("bibliography_evidence", []), list) else []}, block_map)["evidence"],
            "scope": card.get("scope"),
        }
        groups = {
            "research_question": {"research_question", "objective"},
            "data": {"data"}, "methods": {"method", "condition"},
            "main_findings": {"result"}, "conclusions": {"conclusion"},
            "limitations": {"limitation"}, "prerequisites": {"prerequisite"},
        }
        for field, roles in groups.items():
            view[field] = [c for c in related
                           if isinstance(c.get("roles", []), list)
                           and roles.intersection(r for r in c.get("roles", []) if isinstance(r, str))]
        cards.append(view)
    section_views = []
    section_lookup = {(s["source_id"], sec["section_id"]): sec
                      for s in index["sources"] for sec in s["sections"]}
    raw_notes = notes.get("section_notes", []) if isinstance(notes.get("section_notes", []), list) else []
    for note in raw_notes:
        if not isinstance(note, dict):
            continue
        section = section_lookup.get((note.get("source_id"), note.get("section_id")), {})
        claim_ids = note.get("claim_ids", []) if isinstance(note.get("claim_ids", []), list) else []
        linked = [claim_map[cid] for cid in claim_ids if isinstance(cid, str) and cid in claim_map]
        view = {
            "source_id": note.get("source_id"), "section_id": note.get("section_id"),
            "section_title": section.get("title"), "section_order": section.get("order"),
            "parent_id": section.get("parent_id"), "pdf_pages": section.get("pages", []),
            "xml_path": section.get("xml_path"), "summary": note.get("summary"),
            "transition_from_previous": note.get("transition_from_previous"),
            "status": note.get("status"), "exclusion_reason": note.get("exclusion_reason"),
            "claims": copy.deepcopy(linked),
        }
        section_views.append(view)
    answers = []
    raw_answers = notes.get("question_answers", []) if isinstance(notes.get("question_answers", []), list) else []
    for answer in raw_answers:
        if not isinstance(answer, dict):
            continue
        view = copy.deepcopy(answer)
        direct_evidence = answer.get("evidence", []) if isinstance(answer.get("evidence", []), list) else []
        view["evidence"] = claim_view({"evidence": direct_evidence}, block_map)["evidence"]
        claim_ids = answer.get("claim_ids", []) if isinstance(answer.get("claim_ids", []), list) else []
        view["supporting_claims"] = [copy.deepcopy(claim_map[cid]) for cid in claim_ids
                                     if isinstance(cid, str) and cid in claim_map]
        answers.append(view)
    primary = notes.get("primary_source_id")
    primary_card = next((card for card in cards if card.get("source_id") == primary), None)
    if len(cards) == 1:
        primary_card = cards[0]
    concepts = [copy.deepcopy(c) for c in notes.get("concepts", []) if isinstance(c, dict)] if isinstance(notes.get("concepts", []), list) else []
    conflicts = [copy.deepcopy(c) for c in notes.get("conflicts", []) if isinstance(c, dict)] if isinstance(notes.get("conflicts", []), list) else []
    unreported = [copy.deepcopy(c) for c in notes.get("unreported", []) if isinstance(c, dict)] if isinstance(notes.get("unreported", []), list) else []
    views = {
        "paper_card": primary_card,
        "paper_cards": cards,
        "section_notes": section_views,
        "sections": section_views,
        "claims": projected_claims,
        "knowledge_points": concepts,
        "concepts": concepts,
        "question_answers": answers,
        "answers": answers,
        "task_response": answers,
        "conflicts": conflicts,
        "unreported": unreported,
        "sources": source_views(index),
        "uncertainty": copy.deepcopy(notes.get("uncertainty", [])) if isinstance(notes.get("uncertainty", []), list) else [],
    }
    for card in cards:
        views[f"paper_card:{card.get('source_id')}"] = card
    return views


def resolve_uses(value: Any, views: dict[str, Any], notes: dict[str, Any], errors: list[dict[str, Any]]) -> Any:
    if isinstance(value, list):
        return [resolve_uses(item, views, notes, errors) for item in value]
    if not isinstance(value, dict):
        return value
    if "$use" in value:
        key = value["$use"]
        resolved: Any
        if not isinstance(key, str):
            errors.append({"code": "invalid_use_reference", "severity": "error"})
            return None
        if key in views:
            resolved = copy.deepcopy(views[key])
        else:
            collections = ("claims", "concepts", "question_answers", "conflicts")
            resolved = None
            for collection in collections:
                id_field = {"claims": "claim_id", "concepts": "concept_id",
                            "question_answers": "question_id", "conflicts": "conflict_id"}[collection]
                items = views["claims"] if collection == "claims" else notes.get(collection, [])
                if not isinstance(items, list):
                    continue
                item = next((x for x in items if isinstance(x, dict) and x.get(id_field) == key), None)
                if item is not None:
                    resolved = copy.deepcopy(item)
                    break
            if resolved is None:
                errors.append({"code": "unresolved_use", "severity": "error", "reference": key})
        field = value.get("field")
        if field and not isinstance(field, str):
            errors.append({"code": "invalid_use_field", "severity": "error", "reference": key})
            return None
        if field and isinstance(resolved, dict):
            resolved = copy.deepcopy(resolved.get(field))
            if resolved is None:
                errors.append({"code": "unresolved_use_field", "severity": "error",
                               "reference": key, "field": field})
        return resolved
    return {key: resolve_uses(item, views, notes, errors) for key, item in value.items()}


def deep_merge(base: Any, patch: Any) -> Any:
    if isinstance(base, dict) and isinstance(patch, dict):
        result = copy.deepcopy(base)
        for key, value in patch.items():
            result[key] = deep_merge(result[key], value) if key in result else copy.deepcopy(value)
        return result
    return copy.deepcopy(patch)


def auto_project_result(result: dict[str, Any], views: dict[str, Any]) -> dict[str, Any]:
    aliases = {
        "paper_card": "paper_card", "paper_cards": "paper_cards",
        "section_notes": "section_notes", "chapter_notes": "section_notes", "sections": "sections",
        "claims": "claims", "knowledge_points": "knowledge_points", "concepts": "concepts",
        "question_answers": "question_answers", "answers": "answers", "task_response": "task_response",
        "conflicts": "conflicts", "unreported": "unreported", "sources": "sources",
    }
    for key in list(result):
        normalized_key = re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_")
        if normalized_key in aliases and empty_value(result[key]):
            result[key] = copy.deepcopy(views[aliases[normalized_key]])
    return result


def validate_projected_answers(result: dict[str, Any], views: dict[str, Any]) -> list[dict[str, Any]]:
    """Direct answer patches must not bypass the canonical evidence checks."""
    bound_quotes = [str(e.get("quote", "")) for claim in views["claims"]
                    for e in claim.get("evidence", []) if isinstance(e, dict)]
    for answer in views["question_answers"]:
        for evidence in answer.get("evidence", []):
            if isinstance(evidence, dict):
                bound_quotes.append(str(evidence.get("quote", "")))
    available = number_keys(" ".join(bound_quotes))
    findings = []
    for key, value in result.items():
        normalized_key = re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_")
        if normalized_key not in {"main_result", "answer", "final_answer", "task_answer", "task_response"}:
            continue
        if not isinstance(value, (str, int, float)) or isinstance(value, bool):
            continue
        missing = sorted(number_keys(value) - available)
        if missing:
            findings.append({"code": "projected_answer_number_outside_evidence", "severity": "error",
                             "field": key, "numbers": missing,
                             "action": "Use $use to cite a canonical claim or add the direct answer's own evidence"})
    return findings


def number_keys(text: Any) -> set[str]:
    value = unicodedata.normalize("NFKC", str(text or ""))
    value = value.replace("−", "-").replace("–", "-")
    tokens = re.findall(r"(?<![A-Za-z0-9_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d*\.\d+|\d+)(?:[eE][-+]?\d+)?%?", value)
    keys = set()
    for token in tokens:
        suffix = "%" if token.endswith("%") else ""
        raw = token.rstrip("%").replace(",", "").lstrip("+")
        try:
            from decimal import Decimal
            number = Decimal(raw).normalize()
            keys.add(format(number, "f") + suffix)
        except Exception:
            keys.add(raw + suffix)
    return keys


def iter_evidence(value: Any, path: str = "notes") -> list[tuple[str, dict[str, Any]]]:
    found = []
    if isinstance(value, dict):
        if "block_id" in value and "quote" in value:
            found.append((path, value))
        for key, item in value.items():
            found.extend(iter_evidence(item, f"{path}.{key}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(iter_evidence(item, f"{path}[{index}]"))
    return found


def validate_notes(index: dict[str, Any], notes: dict[str, Any]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    source_map = {s["source_id"]: s for s in index["sources"]}
    block_map = {b["block_id"]: b for s in index["sources"] for b in s["blocks"]}
    section_map = {(s["source_id"], sec["section_id"]): sec for s in index["sources"] for sec in s["sections"]}
    collection_names = ("paper_cards", "section_notes", "claims", "concepts", "question_answers",
                        "conflicts", "unreported", "uncertainty", "change_records")
    collections: dict[str, list[Any]] = {}
    for name in collection_names:
        value = notes.get(name, [])
        if not isinstance(value, list):
            findings.append({"code": "invalid_notes_collection", "severity": "error",
                             "path": name, "actual": type(value).__name__})
            value = []
        collections[name] = value
    claims = collections["claims"]
    cards = collections["paper_cards"]
    section_notes = collections["section_notes"]
    answers = collections["question_answers"]
    claim_map: dict[str, Any] = {}

    if (not isinstance(notes.get("status"), str)
            or notes.get("status") not in {"success", "partial", "failed", "unable_to_determine"}):
        findings.append({"code": "invalid_notes_status", "severity": "error", "value": notes.get("status")})
    if not index["sources"]:
        findings.append({"code": "no_sources", "severity": "error"})
    elif not usable_sources(index):
        findings.append({"code": "no_usable_sources", "severity": "error",
                         "action": "Preserve the source failures and set failed; do not interpret unreadable materials"})
    for source in index["sources"]:
        if source["status"] == "failed":
            findings.append({"code": "source_unreadable", "severity": "error", "source_id": source["source_id"]})
        elif source["status"] == "partial":
            findings.append({"code": "source_parse_partial", "severity": "warning", "source_id": source["source_id"]})
    if index.get("case_id") is None:
        findings.append({"code": "missing_case_id", "severity": "error"})

    for position, card in enumerate(cards):
        if not isinstance(card, dict):
            findings.append({"code": "invalid_paper_card", "severity": "error", "path": f"paper_cards[{position}]"})
            continue
        if not isinstance(card.get("source_id"), str) or card.get("source_id") not in source_map:
            findings.append({"code": "unknown_card_source", "severity": "error", "path": f"paper_cards[{position}]"})
        overrides = card.get("bibliography_overrides", {})
        if not isinstance(overrides, dict):
            findings.append({"code": "invalid_bibliography_overrides", "severity": "error",
                             "source_id": card.get("source_id")})
        if not isinstance(card.get("bibliography_evidence", []), list):
            findings.append({"code": "invalid_bibliography_evidence", "severity": "error",
                             "source_id": card.get("source_id")})
        if isinstance(overrides, dict) and overrides:
            unknown = set(overrides) - {"title", "authors", "doi", "journal", "year"}
            if unknown:
                findings.append({"code": "unknown_bibliography_override", "severity": "error",
                                 "fields": sorted(unknown)})
            if not card.get("bibliography_evidence"):
                findings.append({"code": "bibliography_override_without_evidence", "severity": "error",
                                 "source_id": card.get("source_id")})

    for position, claim in enumerate(claims):
        path = f"claims[{position}]"
        if not isinstance(claim, dict):
            findings.append({"code": "invalid_claim_type", "severity": "error", "path": path})
            continue
        claim_id = claim.get("claim_id")
        if not isinstance(claim_id, str) or not claim_id:
            findings.append({"code": "missing_claim_id", "severity": "error", "path": path})
            continue
        if claim_id in claim_map:
            findings.append({"code": "duplicate_claim_id", "severity": "error", "claim_id": claim_id})
        claim_map[claim_id] = claim
        source_id = claim.get("source_id")
        section_id = claim.get("section_id")
        if not isinstance(source_id, str) or source_id not in source_map:
            findings.append({"code": "unknown_claim_source", "severity": "error", "claim_id": claim_id})
        if (not isinstance(section_id, str) or not isinstance(source_id, str)
                or (source_id, section_id) not in section_map):
            findings.append({"code": "unknown_claim_section", "severity": "error", "claim_id": claim_id,
                             "section_id": section_id})
        if not claim.get("text"):
            findings.append({"code": "empty_claim_text", "severity": "error", "claim_id": claim_id})
        roles = claim.get("roles", [])
        if (not isinstance(roles, list) or not roles
                or any(not isinstance(role, str) or role not in ROLES for role in roles)):
            findings.append({"code": "invalid_claim_roles", "severity": "error", "claim_id": claim_id,
                             "allowed": sorted(ROLES)})
        if claim.get("basis", "source_reported") not in {"source_reported", "agent_inferred"}:
            findings.append({"code": "invalid_claim_basis", "severity": "error", "claim_id": claim_id})
        evidence = claim.get("evidence", [])
        if not isinstance(evidence, list):
            findings.append({"code": "invalid_claim_evidence", "severity": "error", "claim_id": claim_id})
        elif claim.get("basis", "source_reported") == "source_reported" and not evidence:
            findings.append({"code": "missing_claim_evidence", "severity": "error", "claim_id": claim_id})
        if isinstance(evidence, list):
            anchored_blocks = [block_map.get(item.get("block_id")) for item in evidence
                               if isinstance(item, dict)]
            for block in anchored_blocks:
                if block is not None and block.get("source_id") != source_id:
                    findings.append({"code": "claim_evidence_source_mismatch", "severity": "error",
                                     "claim_id": claim_id, "claim_source_id": source_id,
                                     "evidence_source_id": block.get("source_id")})
            if claim.get("basis", "source_reported") == "source_reported" and anchored_blocks:
                if not any(block is not None and block.get("source_id") == source_id
                           and block.get("section_id") == section_id for block in anchored_blocks):
                    findings.append({"code": "claim_evidence_section_mismatch", "severity": "warning",
                                     "claim_id": claim_id, "claim_section_id": section_id,
                                     "action": "Review section alignment; do not downgrade when the cross-section evidence supports the whole claim"})

    for path, evidence in iter_evidence(notes):
        block_id = evidence.get("block_id")
        block = block_map.get(block_id) if isinstance(block_id, str) else None
        if block is None:
            findings.append({"code": "unknown_evidence_block", "severity": "error", "path": path,
                             "block_id": block_id})
            continue
        if evidence.get("source_id") and evidence["source_id"] != block["source_id"]:
            findings.append({"code": "evidence_source_mismatch", "severity": "error", "path": path})
        if evidence.get("section_id") and evidence["section_id"] != block.get("section_id"):
            findings.append({"code": "evidence_section_mismatch", "severity": "error", "path": path})
        if evidence.get("pdf_page") is not None and evidence["pdf_page"] != block.get("pdf_page"):
            findings.append({"code": "evidence_page_mismatch", "severity": "error", "path": path,
                             "claimed_page": evidence["pdf_page"], "actual_page": block.get("pdf_page")})
        if evidence.get("xml_path") is not None and evidence["xml_path"] != block.get("xml_path"):
            findings.append({"code": "evidence_xml_path_mismatch", "severity": "error", "path": path,
                             "claimed_path": evidence["xml_path"], "actual_path": block.get("xml_path")})
        if evidence.get("row_index") is not None and evidence["row_index"] != block.get("row_index"):
            findings.append({"code": "evidence_row_mismatch", "severity": "error", "path": path})
        quote = evidence.get("quote")
        if not isinstance(quote, str) or not normalized(quote):
            findings.append({"code": "empty_evidence_quote", "severity": "error", "path": path})
        elif normalized(quote) not in normalized(block.get("text", "")):
            findings.append({"code": "quote_not_in_anchor", "severity": "error", "path": path,
                             "block_id": block_id})
        elif len(normalized(quote)) > 800:
            findings.append({"code": "evidence_quote_too_broad", "severity": "warning", "path": path,
                             "action": "Use the shortest sufficient contiguous source span"})
        column = evidence.get("column_index")
        if column is not None:
            cells = block.get("cells", [])
            if not isinstance(column, int) or column < 1 or column > len(cells):
                findings.append({"code": "invalid_evidence_column", "severity": "error", "path": path})
            elif normalized(quote) not in normalized(cells[column - 1]):
                findings.append({"code": "quote_not_in_table_cell", "severity": "error", "path": path,
                                 "row_index": block.get("row_index"), "column_index": column})

    for claim in claims:
        if not isinstance(claim, dict) or not claim.get("claim_id"):
            continue
        evidence_list = claim.get("evidence", []) if isinstance(claim.get("evidence", []), list) else []
        evidence_text = " ".join(str(e.get("quote", "")) for e in evidence_list if isinstance(e, dict))
        if evidence_text:
            conditions = claim.get("conditions", []) if isinstance(claim.get("conditions", []), list) else []
            claim_text = str(claim.get("text", "")) + " " + " ".join(map(str, conditions))
            claim_text += " " + json.dumps(claim.get("parameters", []), ensure_ascii=False)
            missing = sorted(number_keys(claim_text) - number_keys(evidence_text))
            if missing:
                roles = claim.get("roles", []) if isinstance(claim.get("roles", []), list) else []
                findings.append({"code": "number_outside_bound_evidence",
                                 "severity": "error" if {"result", "data"}.intersection(roles) else "warning",
                                 "claim_id": claim["claim_id"], "numbers": missing,
                                 "action": "Check row/column, unit, sign, uncertainty, and condition; do not search the whole paper for a matching number"})
            parameters = claim.get("parameters", []) if isinstance(claim.get("parameters", []), list) else []
            for parameter in parameters:
                if isinstance(parameter, dict) and parameter.get("unit") and normalized(parameter["unit"]) not in normalized(evidence_text):
                    findings.append({"code": "unit_outside_bound_evidence", "severity": "warning",
                                     "claim_id": claim["claim_id"], "unit": parameter["unit"]})

    note_map: dict[tuple[Any, Any], dict[str, Any]] = {}
    for position, note in enumerate(section_notes):
        if not isinstance(note, dict):
            findings.append({"code": "invalid_section_note", "severity": "error", "path": f"section_notes[{position}]"})
            continue
        if not isinstance(note.get("source_id"), str) or not isinstance(note.get("section_id"), str):
            findings.append({"code": "invalid_section_note_locator", "severity": "error",
                             "path": f"section_notes[{position}]"})
            continue
        key = (note.get("source_id"), note.get("section_id"))
        if key in note_map:
            findings.append({"code": "duplicate_section_note", "severity": "error", "section_id": key[1]})
        note_map[key] = note
    for (source_id, section_id), section in section_map.items():
        note = note_map.get((source_id, section_id))
        if note is None:
            findings.append({"code": "missing_section_note", "severity": "error",
                             "source_id": source_id, "section_id": section_id, "title": section["title"]})
            continue
        if note.get("status") not in {"read", "partially_read", "not_read", "excluded"}:
            findings.append({"code": "invalid_section_status", "severity": "error", "section_id": section_id})
        if note.get("status") == "excluded":
            if not note.get("exclusion_reason"):
                findings.append({"code": "missing_exclusion_reason", "severity": "error", "section_id": section_id})
        elif note.get("status") in {None, "not_read"}:
            findings.append({"code": "section_not_read", "severity": "error", "section_id": section_id,
                             "title": section["title"]})
        elif note.get("status") == "partially_read":
            findings.append({"code": "section_partially_read", "severity": "error", "section_id": section_id,
                             "title": section["title"]})
        claim_ids = note.get("claim_ids", []) if isinstance(note.get("claim_ids", []), list) else []
        if not isinstance(note.get("claim_ids", []), list):
            findings.append({"code": "invalid_section_claim_ids", "severity": "error", "section_id": section_id})
        linked = []
        for claim_id in claim_ids:
            claim = claim_map.get(claim_id) if isinstance(claim_id, str) else None
            if claim is None:
                findings.append({"code": "unknown_section_claim", "severity": "error",
                                 "section_id": section_id, "claim_id": claim_id})
                continue
            linked.append(claim)
            if claim.get("section_id") != section_id:
                findings.append({"code": "section_claim_location_differs", "severity": "warning",
                                 "section_id": section_id, "claim_id": claim_id,
                                 "claim_section_id": claim.get("section_id")})
        if note.get("summary"):
            bound_text = " ".join(str(e.get("quote", "")) for claim in linked
                                  for e in (claim.get("evidence", []) if isinstance(claim.get("evidence", []), list) else [])
                                  if isinstance(e, dict))
            missing = sorted(number_keys(note["summary"]) - number_keys(bound_text))
            if missing:
                findings.append({"code": "summary_number_outside_bound_evidence", "severity": "error",
                                 "section_id": section_id, "numbers": missing})

    transitions: dict[str, int] = {}
    for note in section_notes:
        if not isinstance(note, dict):
            continue
        transition = normalized(note.get("transition_from_previous"))
        if transition:
            transitions[transition] = transitions.get(transition, 0) + 1
    for transition, count in transitions.items():
        if count > 2:
            findings.append({"code": "repeated_template_transition", "severity": "warning", "count": count,
                             "text": transition[:160]})

    answer_ids = {answer.get("question_id") for answer in answers
                  if isinstance(answer, dict) and isinstance(answer.get("question_id"), str)
                  and answer.get("question_id")}
    for expected in initial_questions(index.get("case", {})):
        if expected["question_id"] not in answer_ids:
            findings.append({"code": "missing_question_answer", "severity": "error",
                             "question_id": expected["question_id"], "question": expected["question"]})
    seen_answer_ids: set[str] = set()
    allowed_answer_statuses = {"answered", "partially_answered", "unable_to_determine",
                               "not_answered", "unanswered", "success"}
    for position, answer in enumerate(answers):
        if not isinstance(answer, dict):
            findings.append({"code": "invalid_answer", "severity": "error", "path": f"question_answers[{position}]"})
            continue
        answer_id = answer.get("question_id")
        if not isinstance(answer_id, str) or not answer_id:
            findings.append({"code": "invalid_question_id", "severity": "error", "path": f"question_answers[{position}]"})
        elif answer_id in seen_answer_ids:
            findings.append({"code": "duplicate_question_id", "severity": "error", "question_id": answer_id})
        else:
            seen_answer_ids.add(answer_id)
        if answer.get("status") not in allowed_answer_statuses:
            findings.append({"code": "invalid_answer_status", "severity": "error",
                             "question_id": answer_id, "value": answer.get("status")})
        if answer.get("status") in {"not_answered", "unanswered"}:
            findings.append({"code": "question_not_attempted", "severity": "error",
                             "question_id": answer.get("question_id")})
        if answer.get("status") == "partially_answered":
            findings.append({"code": "question_partially_answered", "severity": "error",
                             "question_id": answer.get("question_id")})
        if answer.get("status") in {"answered", "success"} and not answer.get("answer"):
            findings.append({"code": "answered_without_text", "severity": "error", "question_id": answer.get("question_id")})
        claim_ids = answer.get("claim_ids", []) if isinstance(answer.get("claim_ids", []), list) else []
        if not isinstance(answer.get("claim_ids", []), list):
            findings.append({"code": "invalid_answer_claim_ids", "severity": "error", "question_id": answer.get("question_id")})
        direct_evidence = answer.get("evidence", []) if isinstance(answer.get("evidence", []), list) else []
        if (answer.get("answer") and not claim_ids and not direct_evidence
                and answer.get("status") != "unable_to_determine"):
            findings.append({"code": "answer_without_evidence", "severity": "error", "question_id": answer.get("question_id")})
        linked = []
        for claim_id in claim_ids:
            if not isinstance(claim_id, str) or claim_id not in claim_map:
                findings.append({"code": "unknown_answer_claim", "severity": "error",
                                 "question_id": answer.get("question_id"), "claim_id": claim_id})
            else:
                linked.append(claim_map[claim_id])
        if answer.get("status") in {"unable_to_determine", "unanswered", "not_answered"} and not answer.get("uncertainty"):
            findings.append({"code": "unanswered_without_reason", "severity": "warning", "question_id": answer.get("question_id")})
        if answer.get("answer"):
            bound_text = " ".join(str(e.get("quote", "")) for e in direct_evidence if isinstance(e, dict))
            bound_text += " " + " ".join(str(e.get("quote", "")) for claim in linked
                                         for e in (claim.get("evidence", []) if isinstance(claim.get("evidence", []), list) else [])
                                         if isinstance(e, dict))
            missing = sorted(number_keys(answer["answer"]) - number_keys(bound_text))
            if missing:
                findings.append({"code": "answer_number_outside_bound_evidence", "severity": "error",
                                 "question_id": answer.get("question_id"), "numbers": missing})

    for conflict in collections["conflicts"]:
        if not isinstance(conflict, dict):
            findings.append({"code": "invalid_conflict", "severity": "error"})
            continue
        claim_ids = conflict.get("claim_ids", []) if isinstance(conflict.get("claim_ids", []), list) else []
        if len(claim_ids) < 2:
            findings.append({"code": "conflict_needs_two_claims", "severity": "warning",
                             "conflict_id": conflict.get("conflict_id")})
        if conflict.get("status") not in {"unresolved", "explained_by_source"}:
            findings.append({"code": "invalid_conflict_status", "severity": "error", "conflict_id": conflict.get("conflict_id")})
    for item in collections["unreported"]:
        if not isinstance(item, dict) or not item.get("item") or not item.get("reason"):
            findings.append({"code": "invalid_unreported_item", "severity": "error"})
        elif not item.get("searched_blocks"):
            findings.append({"code": "unreported_without_search_locations", "severity": "warning", "item": item.get("item")})

    aliases: dict[str, str] = {}
    for concept in collections["concepts"]:
        if not isinstance(concept, dict):
            findings.append({"code": "invalid_concept", "severity": "error"})
            continue
        alias_values = concept.get("aliases", []) if isinstance(concept.get("aliases", []), list) else []
        names = [concept.get("canonical_name", "")] + alias_values
        definition = concept.get("definition_claim_id")
        if definition and (not isinstance(definition, str) or definition not in claim_map):
            findings.append({"code": "unknown_concept_definition", "severity": "error",
                             "concept_id": concept.get("concept_id"), "claim_id": definition})
        for name in names:
            key = normalized(name)
            if key in aliases and aliases[key] != concept.get("concept_id"):
                findings.append({"code": "possible_duplicate_concept", "severity": "warning",
                                 "concept_ids": [aliases[key], concept.get("concept_id")], "alias": name})
            else:
                aliases[key] = concept.get("concept_id")
    return findings


def uncertainty_view(index: dict[str, Any], notes: dict[str, Any],
                     findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    raw_uncertainty = notes.get("uncertainty", [])
    items = copy.deepcopy(raw_uncertainty) if isinstance(raw_uncertainty, list) else []
    unreported = notes.get("unreported", []) if isinstance(notes.get("unreported", []), list) else []
    conflicts = notes.get("conflicts", []) if isinstance(notes.get("conflicts", []), list) else []
    items.extend({"type": "unreported", **copy.deepcopy(item)} for item in unreported if isinstance(item, dict))
    items.extend({"type": "source_conflict", **copy.deepcopy(item)} for item in conflicts if isinstance(item, dict))
    items.extend(extraction_uncertainties(index))
    items.extend({"type": "validation", **copy.deepcopy(f)} for f in findings
                 if f.get("severity") == "error")
    return items


def markdown_evidence(evidence: list[dict[str, Any]]) -> str:
    chunks = []
    for item in evidence:
        if not isinstance(item, dict):
            continue
        locator = item.get("block_id", "unknown block")
        if item.get("pdf_page") is not None:
            locator += f", PDF p. {item['pdf_page']}"
        if item.get("xml_path"):
            locator += f", {item['xml_path']}"
        if item.get("row_index") is not None:
            locator += f", row {item['row_index']}"
        if item.get("column_index") is not None:
            locator += f", column {item['column_index']}"
        chunks.append(f"  - Evidence: `{locator}` — “{item.get('quote', '')}”")
    return "\n".join(chunks)


def render_markdown(index: dict[str, Any], notes: dict[str, Any], views: dict[str, Any],
                    findings: list[dict[str, Any]]) -> str:
    lines = ["# Evidence-led literature notes", "", f"- Case ID: `{index.get('case_id')}`",
             f"- Status: `{notes.get('status', 'partial')}`",
             "- This document is generated from `notes.json`; edit that canonical file, not this rendering.", ""]
    lines += ["## Sources", ""]
    for source in views["sources"]:
        card = next((c for c in views["paper_cards"] if c.get("source_id") == source["source_id"]), None)
        meta = card["bibliography"] if card else source["metadata"]
        lines += [f"### {source['source_id']}: {meta.get('title') or source['path']}", "",
                  f"- File: `{source['path']}`", f"- SHA-256: `{source['sha256']}`",
                  f"- DOI: {meta.get('doi') or 'Not extracted'}",
                  f"- Authors: {'; '.join(meta.get('authors') or []) or 'Not reliably extracted'}",
                  f"- Parse status: `{source['parse_status']}`", ""]
    lines += ["## Chapter-aligned notes", ""]
    for section in views["section_notes"]:
        lines += [f"### {section['section_order']}. {section['section_title']} (`{section['section_id']}`)", "",
                  f"- Status: `{section['status']}`"]
        if section.get("pdf_pages"):
            lines.append(f"- PDF pages: {section['pdf_pages']}")
        if section.get("summary"):
            lines += ["", section["summary"]]
        if section.get("transition_from_previous"):
            lines += ["", f"**Transition from previous section:** {section['transition_from_previous']}"]
        if section.get("exclusion_reason"):
            lines += ["", f"**Exclusion:** {section['exclusion_reason']}"]
        for claim in section["claims"]:
            raw_roles = claim.get("roles", []) if isinstance(claim.get("roles", []), list) else []
            roles = ", ".join(str(role) for role in raw_roles)
            lines += ["", f"**{claim['claim_id']} [{roles}]** {claim.get('text', '')}"]
            if claim.get("conditions"):
                lines.append(f"- Conditions: {'; '.join(map(str, claim['conditions']))}")
            evidence_md = markdown_evidence(claim.get("evidence", []))
            if evidence_md:
                lines.append(evidence_md)
        lines.append("")
    lines += ["## Searchable concepts", ""]
    for concept in views["concepts"]:
        aliases = concept.get("aliases", []) if isinstance(concept.get("aliases", []), list) else []
        related = concept.get("related_claim_ids", []) if isinstance(concept.get("related_claim_ids", []), list) else []
        terms = concept.get("search_terms", []) if isinstance(concept.get("search_terms", []), list) else []
        lines += [f"### {concept.get('concept_id')}: {concept.get('canonical_name')}", "",
                  f"- Aliases: {', '.join(map(str, aliases)) or 'None'}",
                  f"- Definition claim: `{concept.get('definition_claim_id')}`",
                  f"- Related claims: {', '.join(map(str, related)) or 'None'}",
                  f"- Search terms: {', '.join(map(str, terms)) or 'None'}", ""]
    lines += ["## Questions and answers", ""]
    for answer in views["question_answers"]:
        lines += [f"### {answer.get('question_id')}: {answer.get('question')}", "",
                  f"- Status: `{answer.get('status')}`", f"- Answer: {answer.get('answer') or 'Not answered'}",
                  f"- Uncertainty: {answer.get('uncertainty') or 'None'}", ""]
        for claim in answer.get("supporting_claims", []):
            lines.append(f"- `{claim['claim_id']}` {claim.get('text')}")
            evidence_md = markdown_evidence(claim.get("evidence", []))
            if evidence_md:
                lines.append(evidence_md)
        direct_md = markdown_evidence(answer.get("evidence", []))
        if direct_md:
            lines.append("- Direct answer evidence:")
            lines.append(direct_md)
        lines.append("")
    lines += ["## Unreported items and source conflicts", ""]
    for item in views["unreported"]:
        lines.append(f"- **Unreported — {item.get('item')}:** {item.get('reason')}; searched blocks: {item.get('searched_blocks', [])}")
    for conflict in views["conflicts"]:
        lines.append(f"- **Conflict — {conflict.get('topic')}:** `{conflict.get('status')}`; claims: {conflict.get('claim_ids', [])}; {conflict.get('note')}")
    if not views["unreported"] and not views["conflicts"]:
        lines.append("None recorded; this does not prove absence.")
    lines += ["", "## Validation and change records", "",
              f"- Errors: {sum(f.get('severity') == 'error' for f in findings)}",
              f"- Warnings: {sum(f.get('severity') == 'warning' for f in findings)}",
              "- Machine-readable details: `validation.json`.", ""]
    records = notes.get("change_records", []) if isinstance(notes.get("change_records", []), list) else []
    for record in records:
        if isinstance(record, dict):
            lines.append(f"- {record.get('timestamp')}: {record.get('action')} — {record.get('detail')}")
    return "\n".join(lines).rstrip() + "\n"


def command_build(args: argparse.Namespace) -> None:
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    index = load_index(work)
    findings: list[dict[str, Any]] = []
    try:
        notes = read_json(work / NOTES_NAME)
        if not isinstance(notes, dict):
            raise ValueError("notes.json is not a JSON object")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        notes = make_notes(index)
        notes["status"] = "failed"
        notes["change_records"].append({"timestamp": utc_now(), "action": "notes_read_failed",
                                        "detail": f"{type(exc).__name__}: {exc}"})
        findings.append({"code": "invalid_notes_file", "severity": "error", "detail": str(exc)})
    notes["case_id"] = index.get("case_id")
    findings.extend(validate_notes(index, notes))
    views = canonical_views(index, notes)
    try:
        patch = read_json(work / PATCH_NAME, {})
        if not isinstance(patch, dict):
            raise ValueError("answer_patch.json is not a JSON object")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        findings.append({"code": "invalid_answer_patch", "severity": "error", "detail": str(exc)})
        patch = {}
    resolved_patch = resolve_uses(patch, views, notes, findings)
    result = deep_merge(skeleton_result(index), resolved_patch)
    result = auto_project_result(result, views)
    fields = contract_fields(index.get("output_contract"))
    spec_map = dict(fields)
    if not fields and empty_value(result.get("structured_notes")):
        result["structured_notes"] = views
    result["case_id"] = fit_declared_type(index.get("case_id"), spec_map.get("case_id"))
    result["sources"] = fit_declared_type(source_views(index), spec_map.get("sources"))
    records = notes.get("change_records", []) if isinstance(notes.get("change_records", []), list) else []
    result["change_records"] = fit_declared_type(copy.deepcopy(records), spec_map.get("change_records"))
    result["uncertainty"] = fit_declared_type(uncertainty_view(index, notes, findings), spec_map.get("uncertainty"))
    result["artifacts"] = {"editable_notes": "notes.md", "validation": "validation.json"}
    for name, spec in fields:
        if name not in result:
            findings.append({"code": "missing_contract_field", "severity": "error", "field": name})
            result[name] = None
        elif empty_value(result[name]) and name not in {"uncertainty", "change_records", "sources"}:
            normalized_name = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
            allowed_empty = {"conflicts", "unreported", "concepts", "knowledge_points", "limitations", "prerequisites"}
            if normalized_name in {"question_answers", "answers", "task_response"} and not notes.get("question_answers"):
                allowed_empty.add(normalized_name)
            if normalized_name not in allowed_empty:
                severity = "error" if contract_field_required(index.get("output_contract"), name, spec) else "warning"
                findings.append({"code": "empty_contract_field", "severity": severity, "field": name})
        findings.extend(validate_value_spec(result[name], spec, name, [0]))
    findings.extend(validate_projected_answers(result, views))
    errors = sum(f.get("severity") == "error" for f in findings)
    warnings = sum(f.get("severity") == "warning" for f in findings)
    requested_status = notes.get("status", "partial")
    if not usable_sources(index) or requested_status == "failed":
        status = "failed"
    elif errors:
        status = "partial"
    elif requested_status == "unable_to_determine":
        status = "unable_to_determine"
    elif requested_status != "success":
        status = "partial"
    else:
        status = "success"
    notes["status"] = status
    result["status"] = status
    build_record = {"timestamp": utc_now(), "action": "build", "tool_version": VERSION,
                    "detail": f"Projected canonical notes into the original output contract; {errors} errors, {warnings} warnings."}
    result["change_records"] = fit_declared_type(copy.deepcopy(records) + [build_record],
                                                  spec_map.get("change_records"))
    # Include contract/type diagnostics in the final uncertainty artifact as well.
    result["uncertainty"] = fit_declared_type(uncertainty_view(index, notes, findings), spec_map.get("uncertainty"))
    result = project_root_contract(result, index.get("output_contract"))
    validation = {"schema_version": "evidence-led-validation/v1", "timestamp": utc_now(),
                  "status": status, "errors": errors, "warnings": warnings, "findings": findings,
                  "scope_note": "Checks verify declared anchors and constraints, not the semantic completeness of every scientific claim."}
    atomic_text(output / "notes.md", render_markdown(index, notes, views, findings))
    write_json(output / "validation.json", validation)
    write_json(output / "result.json", result)
    print(json.dumps({"status": status, "errors": errors, "warnings": warnings,
                      "result": str(output / "result.json"), "notes": str(output / "notes.md"),
                      "validation": str(output / "validation.json")}, ensure_ascii=False, indent=2))
    if args.strict and errors:
        raise SystemExit(2)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--version", action="version", version=VERSION)
    commands = root.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Index actual sources and save an honest partial result")
    init.add_argument("--input", default="/input")
    init.add_argument("--work", default="/app/work")
    init.add_argument("--output", default="/app/output")
    init.add_argument("--force", action="store_true", help="Explicitly replace an existing initialized work index")
    init.set_defaults(func=command_init)
    outline = commands.add_parser("outline", help="Print source-derived section checklist without full text")
    outline.add_argument("--work", default="/app/work")
    outline.add_argument("--source")
    outline.add_argument("--after-section")
    outline.add_argument("--max-chars", type=int, default=20000)
    outline.set_defaults(func=command_outline)
    read = commands.add_parser("read", help="Read selected source blocks with bounded output")
    read.add_argument("--work", default="/app/work")
    read.add_argument("--source", required=True)
    read.add_argument("--section")
    read.add_argument("--block")
    read.add_argument("--page", type=int)
    read.add_argument("--after")
    read.add_argument("--char-offset", type=int, default=0)
    read.add_argument("--max-chars", type=int, default=12000)
    read.set_defaults(func=command_read)
    search = commands.add_parser("search", help="Literal source search with bounded excerpts")
    search.add_argument("--work", default="/app/work")
    search.add_argument("--query", required=True)
    search.add_argument("--source")
    search.add_argument("--limit", type=int, default=8)
    search.add_argument("--context", type=int, default=900)
    search.add_argument("--max-chars", type=int, default=10000)
    search.set_defaults(func=command_search)
    render = commands.add_parser("render", help="Render one PDF page for visual verification")
    render.add_argument("--work", default="/app/work")
    render.add_argument("--source", required=True)
    render.add_argument("--page", type=int, required=True)
    render.add_argument("--dpi", type=int, default=180)
    render.set_defaults(func=command_render)
    ocr = commands.add_parser("ocr", help="OCR one page only when tesseract is available")
    ocr.add_argument("--work", default="/app/work")
    ocr.add_argument("--source", required=True)
    ocr.add_argument("--page", type=int, required=True)
    ocr.add_argument("--section")
    ocr.add_argument("--dpi", type=int, default=220)
    ocr.add_argument("--language", default="eng")
    ocr.set_defaults(func=command_ocr)
    build = commands.add_parser("build", help="Validate canonical notes and write final artifacts")
    build.add_argument("--work", default="/app/work")
    build.add_argument("--output", default="/app/output")
    build.add_argument("--strict", action="store_true", help="Return exit 2 on errors after saving artifacts")
    build.set_defaults(func=command_build)
    return root


def main() -> None:
    args = parser().parse_args()
    try:
        args.func(args)
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
