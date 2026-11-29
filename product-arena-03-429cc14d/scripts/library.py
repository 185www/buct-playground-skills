#!/usr/bin/env python3
"""Conservative reference parsing, identity decisions, and format projection.

Standard library only. Parsers preserve source locators and never invent metadata.
"""
from __future__ import annotations

import json
import re
import unicodedata
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

FIELDS = ("title", "authors", "year", "container_title", "volume", "issue",
          "pages", "doi", "url", "type", "publisher", "abstract", "language",
          "isbn", "issn", "archive_id", "keywords", "edition", "address")


def read_text(path: str | Path) -> str:
    data = Path(path).read_bytes()
    if b"\x00" in data[:4096]:
        raise ValueError("NUL bytes: not a supported text export")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    raise ValueError("text is neither valid UTF-8 nor GB18030")


def clean(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\u200b", "")
    text = re.sub(r"[{}]", "", text)
    text = re.sub(r"\\[a-zA-Z]+\s*", "", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_doi(value: Any) -> str:
    doi = clean(value).strip().strip("<>")
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)", "", doi,
                 flags=re.I)
    return doi.strip().rstrip(".,;，。；").casefold()


def valid_doi(value: Any) -> bool:
    doi = normalize_doi(value)
    if not re.fullmatch(r"10\.\d{4,9}/[^\s?#]+", doi):
        return False
    suffix = doi.split("/", 1)[1]
    return suffix not in {"n/a", "none", "unknown", "pending", "doi", "placeholder",
                          "example", "example.doi", "your-doi", "your_doi", "xxxx", "xxxxx"}


def canonical_type(value: Any) -> str:
    # EndNote tagged exports use display names such as "Journal Article".
    raw = re.sub(r"[\s_]+", "-", clean(value).casefold())
    if not raw:
        return "unknown"
    mappings = {
        "jour": "article", "journal": "article", "journal-article": "article",
        "article-journal": "article", "17": "article", "book": "book", "6": "book",
        "chap": "chapter", "book-section": "chapter", "chapter": "chapter", "5": "chapter",
        "conf": "conference", "cpaper": "conference", "inproceedings": "conference",
        "paper-conference": "conference", "conference-paper": "conference", "10": "conference", "thes": "thesis",
        "thesis": "thesis", "dissertation": "thesis", "27": "thesis",
        "rprt": "report", "report": "report", "32": "report", "elec": "web",
        "web-page": "web", "web": "web", "online": "web", "preprint": "preprint",
    }
    return mappings.get(raw, raw)


def norm_title(value: Any) -> str:
    text = unicodedata.normalize("NFKC", clean(value)).casefold()
    return "".join(ch for ch in text if ch.isalnum())


def first_author(record: dict[str, Any]) -> str:
    authors = record.get("authors") or []
    if not authors:
        return ""
    name = unicodedata.normalize("NFKC", str(authors[0])).casefold()
    if "," in name:
        name = name.split(",", 1)[0]
    else:
        parts = name.split()
        if parts and all(ord(ch) < 128 for ch in name):
            name = parts[-1]
    return re.sub(r"[^\w\u3400-\u9fff]", "", name)


def author_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        out = []
        for item in value:
            if isinstance(item, dict):
                literal = clean(item.get("literal"))
                family, given = clean(item.get("family")), clean(item.get("given"))
                name = literal or (f"{family}, {given}" if family and given else family or given)
            else:
                name = clean(item)
            if name:
                out.append(name)
        return out
    return [clean(x) for x in re.split(r"\s+and\s+|;", str(value), flags=re.I) if clean(x)]


def _field(source: dict[str, Any], *names: str) -> Any:
    lowered = {str(k).casefold().replace("-", "_"): v for k, v in source.items()}
    for name in names:
        key = name.casefold().replace("-", "_")
        if key in lowered and lowered[key] not in (None, "", []):
            return lowered[key]
    return None


def canonical_record(fields: dict[str, Any], source: str, index: int,
                     cite_key: str = "") -> dict[str, Any]:
    authors = _field(fields, "authors", "author", "au", "a1", "creators")
    record = {
        "title": clean(_field(fields, "title", "t1", "ti", "ct")),
        "authors": author_list(authors),
        "year": clean(_field(fields, "year", "py", "yr", "d1", "date", "issued")),
        "container_title": clean(_field(fields, "container_title", "container-title",
                                               "journal", "j2", "jf", "jo", "t2", "booktitle")),
        "volume": clean(_field(fields, "volume", "vl", "vo")),
        "issue": clean(_field(fields, "issue", "number", "is", "cp")),
        "pages": clean(_field(fields, "pages", "page", "op", "sp")),
        "doi": normalize_doi(_field(fields, "doi", "do", "r", "electronic_resource_num")),
        "url": clean(_field(fields, "url", "ur", "u", "lk")),
        "type": canonical_type(_field(fields, "type", "ty", "rt", "genre")),
        "publisher": clean(_field(fields, "publisher", "pb", "pub")),
        "abstract": clean(_field(fields, "abstract", "ab", "x", "n2", "k1")),
        "language": clean(_field(fields, "language", "la")),
        "isbn": clean(_field(fields, "isbn", "sn")),
        "issn": clean(_field(fields, "issn", "sn")),
        "archive_id": clean(_field(fields, "archive_id", "eprint", "arxiv")),
        "keywords": clean(_field(fields, "keywords", "keyword", "kw", "k1")),
        "edition": clean(_field(fields, "edition", "et")),
        "address": clean(_field(fields, "address", "ad", "pp")),
        "citation_key": clean(cite_key or _field(fields, "citation_key", "key", "id")),
    }
    record["year"] = (re.search(r"(?:18|19|20|21)\d{2}", record["year"]) or [""])[0] \
        if re.search(r"(?:18|19|20|21)\d{2}", record["year"]) else record["year"]
    record.update({"source_file": source, "source_index": index,
                   "raw_fields": {str(k): v for k, v in fields.items()}})
    return record


def parse_bibtex(text: str, source: str) -> list[dict[str, Any]]:
    """Parse normal entries, case-insensitive @string macros, and # concatenation."""
    # Keep literal/macro atoms until all blocks have been read. This permits
    # forward references and gives a later @string definition precedence.
    Value = list[tuple[bool, str]]
    pending: list[tuple[str, str, dict[str, Value], int]] = []
    strings: dict[str, Value] = {}
    records, i, n = [], 0, len(text)

    def parse_value(container: str, p: int, owner: str) -> tuple[Value, int]:
        atoms: Value = []
        while True:
            while p < len(container) and container[p].isspace():
                p += 1
            if p >= len(container) or container[p] in ",\n":
                if not atoms:
                    raise ValueError(f"Missing value in BibTeX field {owner}")
                break
            if container[p] == "{":
                value_start, p, level = p + 1, p + 1, 1
                while p < len(container) and level:
                    if container[p] == "{" and (p == 0 or container[p - 1] != "\\"):
                        level += 1
                    elif container[p] == "}" and (p == 0 or container[p - 1] != "\\"):
                        level -= 1
                    p += 1
                if level != 0:
                    raise ValueError(f"Unclosed brace in BibTeX field {owner}")
                atoms.append((False, container[value_start:p - 1]))
            elif container[p] == '"':
                value_start, p = p + 1, p + 1
                while p < len(container):
                    if container[p] == '"' and container[p - 1] != "\\":
                        break
                    p += 1
                if p >= len(container) or container[p] != '"':
                    raise ValueError(f"Unclosed quote in BibTeX field {owner}")
                atoms.append((False, container[value_start:p]))
                p += 1
            else:
                value_start = p
                while p < len(container) and container[p] not in ",#\n":
                    p += 1
                value = container[value_start:p].strip()
                if not value:
                    raise ValueError(f"Missing value in BibTeX field {owner}")
                atoms.append((True, value))
            while p < len(container) and container[p].isspace():
                p += 1
            if p < len(container) and container[p] == "#":
                p += 1
                continue
            break
        return atoms, p

    def resolve_value(atoms: Value, stack: tuple[str, ...] = ()) -> str:
        parts = []
        for is_macro, value in atoms:
            key = value.casefold()
            if not is_macro or key not in strings:
                parts.append(value)
            else:
                if key in stack:
                    raise ValueError(f"Cyclic BibTeX @string definition: {key}")
                parts.append(resolve_value(strings[key], stack + (key,)))
        return clean("".join(parts))

    while i < n:
        at = text.find("@", i)
        if at < 0:
            break
        match = re.match(r"@\s*(\w+)\s*([({])", text[at:])
        if not match:
            i = at + 1
            continue
        kind = match.group(1).casefold()
        opening = match.group(2)
        closing = "}" if opening == "{" else ")"
        pos = at + match.end()
        start = pos
        depth, quoted, escaped = 1, False, False
        while pos < n and depth:
            ch = text[pos]
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                quoted = not quoted
            elif not quoted:
                if ch == opening:
                    depth += 1
                elif ch == closing:
                    depth -= 1
            pos += 1
        if depth != 0 or quoted:
            raise ValueError(f"Unclosed BibTeX entry beginning at character {at}")
        body = text[start:pos - 1]
        i = pos
        if kind in {"comment", "preamble"} or not body:
            continue
        if kind == "string":
            assignment = re.match(r"\s*([A-Za-z][\w-]*)\s*=\s*", body)
            if not assignment:
                raise ValueError(f"Malformed BibTeX @string at character {at}")
            atoms, end = parse_value(body, assignment.end(), assignment.group(1))
            if body[end:].strip(" ,\t\r\n"):
                raise ValueError(f"Trailing content in BibTeX @string {assignment.group(1)}")
            strings[assignment.group(1).casefold()] = atoms
            continue
        comma = body.find(",")
        if comma < 0:
            raise ValueError(f"BibTeX entry @{kind} lacks a citation-key comma at character {at}")
        key, fields_text = body[:comma].strip(), body[comma + 1:]
        fields, p = {}, 0
        while p < len(fields_text):
            while p < len(fields_text) and (fields_text[p].isspace() or fields_text[p] == ","):
                p += 1
            if p >= len(fields_text):
                break
            name_match = re.match(r"([A-Za-z][\w-]*)\s*=\s*", fields_text[p:])
            if not name_match:
                raise ValueError(f"Malformed BibTeX near field {fields_text[p:p + 40]!r} in {key}")
            name = name_match.group(1)
            p += name_match.end()
            value, p = parse_value(fields_text, p, f"{name} of {key}")
            fields[name] = value
        pending.append((kind, key, fields, at))
    for kind, key, field_atoms, _ in pending:
        fields = {name: resolve_value(value) for name, value in field_atoms.items()}
        fields.setdefault("type", kind)
        records.append(canonical_record(fields, source, len(records) + 1, key))
    return records


RIS_MAP = {
    "TY": "type", "RT": "type", "TI": "title", "T1": "title", "CT": "title",
    "AU": "authors", "A1": "authors", "PY": "year", "YR": "year", "Y1": "year",
    "D1": "date", "JO": "container_title", "JF": "container_title", "J2": "container_title",
    "T2": "container_title", "VL": "volume", "VO": "volume", "IS": "issue", "CP": "issue",
    "SP": "sp", "EP": "ep", "OP": "pages", "DO": "doi", "UR": "url", "LK": "url",
    "AB": "abstract", "N2": "abstract", "X": "abstract", "PB": "publisher", "PP": "address",
    "SN": "issn", "LA": "language", "KW": "keywords", "K1": "keywords", "ID": "citation_key",
}


def parse_tagged(text: str, source: str) -> list[dict[str, Any]]:
    """Parse RIS, EndNote tagged text, and common CNKI RefWorks exports."""
    records, fields, active = [], {}, False

    def flush() -> None:
        nonlocal fields, active
        if active and fields:
            if fields.get("sp") or fields.get("ep"):
                fields["pages"] = "-".join(x for x in (fields.get("sp"), fields.get("ep")) if x)
            key = clean(fields.get("citation_key"))
            records.append(canonical_record(fields, source, len(records) + 1, key))
        fields, active = {}, False

    for line in text.splitlines():
        if re.match(r"^%0(?:\s|$)", line):
            flush()
            fields, active = {"type": line[2:].strip()}, True
            continue
        start = re.match(r"^(TY|RT)\s+(?:-\s*)?(.+)$", line)
        end = re.match(r"^(ER|EF)\s*(?:-|$)", line)
        if start:
            flush()
            fields, active = {"type": start.group(2).strip()}, True
            continue
        if end:
            flush()
            continue
        tag = re.match(r"^([A-Z][A-Z0-9])\s{2}-\s?(.*)$", line)
        percent = re.match(r"^%([0-9A-Z@])\s?(.*)$", line)
        generic = re.match(r"^([A-Z][A-Z0-9])\s+(.+)$", line)
        source_tag = ""
        if percent:
            source_tag = "%" + percent.group(1)
            code = {"0": "TY", "A": "AU", "D": "PY", "T": "TI", "J": "JO",
                    "V": "VL", "N": "IS", "P": "OP", "R": "DO", "U": "UR",
                    "X": "AB", "K": "KW", "I": "PB", "F": "ID"}.get(percent.group(1))
            value = percent.group(2)
        elif tag:
            source_tag = tag.group(1)
            code, value = tag.group(1), tag.group(2)
        elif generic and active:
            source_tag = generic.group(1)
            code, value = generic.group(1), generic.group(2)
        else:
            if active and line.strip() and fields:
                last = next(reversed(fields))
                fields[last] = str(fields[last]) + " " + line.strip()
            continue
        if source_tag:
            active = True
            name = RIS_MAP.get(code) if code else None
            if name:
                if name in {"authors", "keywords"} and name in fields:
                    fields[name] = str(fields[name]) + "; " + value.strip()
                else:
                    fields[name] = value.strip()
            else:
                # Preserve exporter-specific tags for later provenance review.
                raw_name = "unmapped_" + re.sub(r"\W", "_", source_tag)
                if raw_name in fields:
                    fields[raw_name] = str(fields[raw_name]) + "; " + value.strip()
                else:
                    fields[raw_name] = value.strip()
    flush()
    return records


def _xml_text(node: ET.Element | None) -> str:
    return clean("".join(node.itertext())) if node is not None else ""


def parse_endnote_xml(text: str, source: str) -> list[dict[str, Any]]:
    root = ET.fromstring(text)
    records = []
    for item in [x for x in root.iter() if x.tag.split("}")[-1] == "record"]:
        def descendants(name: str) -> list[ET.Element]:
            return [x for x in item.iter() if x.tag.split("}")[-1] == name]
        def first(name: str) -> str:
            nodes = descendants(name)
            return _xml_text(nodes[0]) if nodes else ""
        # EndNote commonly stores visible contributor names in <style> children.
        # Read only primary <authors>; do not mix in editors/secondary authors.
        authors = []
        author_containers = descendants("authors")
        for container in author_containers:
            for node in list(container):
                if node.tag.split("}")[-1] == "author":
                    name = _xml_text(node)
                    if name:
                        authors.append(name)
        if not author_containers:
            authors = [_xml_text(x) for x in descendants("author") if _xml_text(x)]
        fields = {
            "title": first("title"),
            "authors": authors,
            "year": first("year"),
            "container_title": first("full-title") or first("secondary-title"),
            "volume": first("volume"), "issue": first("number"), "pages": first("pages"),
            "doi": first("electronic-resource-num"), "url": first("url"),
            "abstract": first("abstract"), "publisher": first("publisher"),
            "isbn": first("isbn"), "keywords": first("keyword"),
            "type": first("ref-type"), "citation_key": first("label"),
        }
        records.append(canonical_record(fields, source, len(records) + 1))
    return records


def parse_json_library(text: str, source: str) -> list[dict[str, Any]]:
    data = json.loads(text)
    if isinstance(data, dict):
        for key in ("records", "references", "items", "library", "bibliography"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
        else:
            # A BibTeX-keyed object is also accepted.
            if data and all(isinstance(v, dict) for v in data.values()):
                data = [dict(v, citation_key=k) for k, v in data.items()]
            else:
                data = [data]
    if not isinstance(data, list):
        return []
    records = []
    for index, item in enumerate(data, 1):
        if not isinstance(item, dict):
            continue
        # Unrelated scientific JSON arrays are not bibliographies.
        if not _field(item, "title", "t1", "ti") and not valid_doi(_field(item, "doi", "do")):
            continue
        if isinstance(item.get("issued"), dict):
            parts = item["issued"].get("date-parts", [])
            if parts and parts[0]:
                item = dict(item, year=str(parts[0][0]))
        records.append(canonical_record(item, source, index,
                                        clean(item.get("citation_key") or item.get("id"))))
    return records


def parse_library(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path)
    text = read_text(p)
    suffix = p.suffix.casefold()
    if suffix == ".bib" or re.search(r"@\w+\s*[({]", text):
        return parse_bibtex(text, str(p))
    if suffix == ".json":
        return parse_json_library(text, str(p))
    if suffix == ".xml":
        return parse_endnote_xml(text, str(p))
    return parse_tagged(text, str(p))


def looks_like_library(path: str | Path) -> bool:
    p = Path(path)
    if p.suffix.casefold() in {".bib", ".ris", ".enw"}:
        return True
    if p.suffix.casefold() not in {".txt", ".xml", ".json"}:
        return False
    try:
        text = read_text(p)[:20000]
    except (OSError, ValueError):
        return False
    return bool(re.search(r"@\w+\s*[({]|^TY\s{2}-|^RT\s+|^%0\s|<\?xml|<xml\b|<records\b|<record\b", text,
                          re.M | re.I))


def compatible_year(a: str, b: str) -> bool:
    return not a or not b or a == b or (a.isdigit() and b.isdigit() and abs(int(a) - int(b)) <= 1)


def duplicate_decisions(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Exact identifiers merge automatically; fuzzy and version relations remain reviewable."""
    parent = list(range(len(records)))
    doi_sets = [{r["doi"]} if valid_doi(r.get("doi")) else set() for r in records]

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        a, b = find(a), find(b)
        if a != b:
            parent[b] = a
            doi_sets[a] |= doi_sets[b]

    reasons: dict[tuple[int, int], str] = {}
    by_doi: dict[str, int] = {}
    for i, rec in enumerate(records):
        if valid_doi(rec["doi"]):
            if rec["doi"] in by_doi:
                j = by_doi[rec["doi"]]
                union(i, j)
                reasons[(min(i, j), max(i, j))] = "identical normalized DOI"
            else:
                by_doi[rec["doi"]] = i
    by_title: dict[str, list[int]] = {}
    for i, rec in enumerate(records):
        if len(norm_title(rec["title"])) >= 8:
            by_title.setdefault(norm_title(rec["title"]), []).append(i)
    review = []
    for indices in by_title.values():
        for offset, i in enumerate(indices):
            for j in indices[offset + 1:]:
                a, b = records[i], records[j]
                author_same = bool(first_author(a) and first_author(b) and first_author(a) == first_author(b))
                year_same = bool(a["year"] and b["year"] and a["year"] == b["year"])
                doi_conflict = bool(valid_doi(a["doi"]) and valid_doi(b["doi"]) and a["doi"] != b["doi"])
                component_conflict = len(doi_sets[find(i)] | doi_sets[find(j)]) > 1
                evidence = {"a": a["record_id"], "b": b["record_id"],
                            "normalized_title": norm_title(a["title"]),
                            "first_authors": [first_author(a), first_author(b)],
                            "years": [a["year"], b["year"]], "dois": [a["doi"], b["doi"]]}
                if author_same and year_same and not doi_conflict and not component_conflict:
                    union(i, j)
                    reasons[(min(i, j), max(i, j))] = "exact normalized title with identical author/year and no component DOI conflict"
                else:
                    review.append({"decision": "review", "reason": (
                        "same title but conflicting DOI/version in records or connected candidates" if doi_conflict or component_conflict else
                        "same title but missing/mismatched author or year; do not auto-merge"), "evidence": evidence})
    # Near-title matches are candidates only, never automatic merges. Cache and block
    # comparisons to avoid quadratic fuzzy matching on unrelated large libraries.
    title_cache = [norm_title(r["title"]) for r in records]
    near_candidates = 0
    for i, a in enumerate(records):
        ta = title_cache[i]
        if len(ta) < 20 or not first_author(a):
            continue
        for j in range(i + 1, len(records)):
            b = records[j]
            tb = title_cache[j]
            if find(i) == find(j) or ta == tb or first_author(a) != first_author(b):
                continue
            if not compatible_year(a["year"], b["year"]) or min(len(ta), len(tb)) / max(len(ta), len(tb), 1) < 0.8:
                continue
            if ta[:4] != tb[:4]:
                continue
            ratio = SequenceMatcher(None, ta, tb).ratio()
            if ratio >= 0.90:
                review.append({"decision": "review", "reason": "similar title; requires human/source confirmation",
                               "similarity": round(ratio, 4),
                               "evidence": {"a": a["record_id"], "b": b["record_id"],
                                            "titles": [a["title"], b["title"]],
                                            "dois": [a["doi"], b["doi"]]}})
                near_candidates += 1
                if near_candidates >= 200:
                    break
        if near_candidates >= 200:
            break
    grouped: dict[int, list[int]] = {}
    for i in range(len(records)):
        grouped.setdefault(find(i), []).append(i)
    groups = []
    for indices in grouped.values():
        if len(indices) > 1:
            groups.append({"record_ids": [records[i]["record_id"] for i in indices],
                           "decision": "merge", "automatic": True,
                           "reasons": [reason for (a, b), reason in reasons.items()
                                       if a in indices and b in indices]})
    return {"automatic_groups": groups, "review_pairs": review,
            "rule": "valid DOI exact, or exact title + identical first author + identical nonempty year; fuzzy/missing/conflicting metadata require review"}


def merge_work_group(records: list[dict[str, Any]], work_id: str,
                     preferred_id: str = "") -> dict[str, Any]:
    ordered = sorted(records, key=lambda r: (r["record_id"] != preferred_id,
                    -sum(bool(r.get(k)) for k in FIELDS), r["record_id"]))
    work: dict[str, Any] = {k: [] if k == "authors" else "" for k in FIELDS}
    conflicts = {}
    for field in FIELDS:
        values = []
        for rec in ordered:
            value = rec.get(field)
            if value and value not in values:
                values.append(value)
        if values:
            work[field] = values[0]
            if len(values) > 1:
                conflicts[field] = values
    work.update({"work_id": work_id, "source_record_ids": [r["record_id"] for r in records],
                 "citation_keys": [r["citation_key"] for r in records if r.get("citation_key")],
                 "source_files": sorted({r["source_file"] for r in records}),
                 "metadata_conflicts": conflicts, "legacy": False})
    return work


def build_works(records: list[dict[str, Any]], decisions: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    keep = {tuple(sorted(x["record_ids"])) for x in decisions.get("keep_separate", [])
            if isinstance(x, dict) and len(x.get("record_ids", [])) == 2}
    for group in decisions.get("merges", []):
        if isinstance(group, dict) and group.get("decision") == "keep_separate":
            ids = group.get("record_ids", [])
            for i, a in enumerate(ids):
                for b in ids[i + 1:]:
                    keep.add(tuple(sorted((a, b))))
    parent = {r["record_id"]: r["record_id"] for r in records}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        if a not in parent or b not in parent:
            raise ValueError(f"Unknown record in merge decision: {a}, {b}")
        a, b = find(a), find(b)
        if a != b:
            parent[b] = a

    auto = duplicate_decisions(records)["automatic_groups"]
    change_records = []
    for group in auto:
        ids = group["record_ids"]
        if any(tuple(sorted((a, b))) in keep for i, a in enumerate(ids) for b in ids[i + 1:]):
            change_records.append({"type": "keep_separate", "record_ids": ids,
                                   "reason": "explicit decision overrides automatic grouping"})
            continue
        for other in ids[1:]:
            union(ids[0], other)
        change_records.append({"type": "merge", "record_ids": ids, "automatic": True,
                               "reason": "; ".join(group.get("reasons", [])) or "exact identifier/title rule"})
    for group in decisions.get("merges", []):
        if not isinstance(group, dict):
            continue
        ids = group.get("record_ids", [])
        if group.get("decision", "merge") == "keep_separate":
            for i, a in enumerate(ids):
                for b in ids[i + 1:]:
                    keep.add(tuple(sorted((a, b))))
            continue
        if len(ids) < 2 or not group.get("reason"):
            raise ValueError("Manual merge requires at least two record_ids and a reason")
        for other in ids[1:]:
            union(ids[0], other)
        change_records.append({"type": "merge", "record_ids": ids, "reason": group["reason"]})
    grouped: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        grouped.setdefault(find(rec["record_id"]), []).append(rec)
    preferred = {g.get("preferred_record_id"): g.get("record_ids", [])
                 for g in decisions.get("merges", []) if isinstance(g, dict)}
    works = []
    for members in sorted(grouped.values(), key=lambda g: min(r["record_id"] for r in g)):
        ids = [r["record_id"] for r in members]
        pref = next((p for p, group in preferred.items() if p in ids and set(ids) <= set(group)), "")
        works.append(merge_work_group(members, f"W{len(works) + 1:03d}", pref))
    return works, change_records


def _western_name(name: str, apa: bool = False) -> str:
    name = clean(name)
    if not name:
        return ""
    if any("\u3400" <= ch <= "\u9fff" for ch in name):
        return name.replace(" ", "")
    if "," in name:
        family, given = [x.strip() for x in name.split(",", 1)]
    else:
        parts = name.split()
        family, given = (parts[-1], " ".join(parts[:-1])) if len(parts) > 1 else (name, "")
    initials = " ".join((part[0].upper() + ".") for part in re.split(r"[\s-]+", given)
                        if part and part[0].isalpha())
    if apa:
        return f"{family}, {initials}" if initials else family
    return f"{family.upper()} {initials.replace('.', '')}".strip()


def format_authors(authors: list[str], style: str) -> str:
    if style == "apa7":
        names = [_western_name(a, True) for a in authors if a]
        if not names:
            return ""
        if len(names) > 20:
            return ", ".join(names[:19]) + ", … " + names[-1]
        if len(names) == 1:
            return names[0]
        if len(names) == 2:
            return f"{names[0]}, & {names[1]}"
        return ", ".join(names[:-1]) + f", & {names[-1]}"
    names = [_western_name(a) for a in authors if a]
    if len(names) > 3:
        suffix = "等" if any(any("\u3400" <= c <= "\u9fff" for c in a) for a in authors[:3]) else "et al."
        return ", ".join(names[:3]) + ", " + suffix
    return ", ".join(names)


def format_reference(work: dict[str, Any], style: str = "gbt7714") -> str:
    if work.get("legacy"):
        return work.get("formatted", "")
    authors = format_authors(work.get("authors", []), style)
    title, year = work.get("title", ""), work.get("year", "")
    container, volume, issue, pages = (work.get(k, "") for k in
                                      ("container_title", "volume", "issue", "pages"))
    pages = pages.replace("--", "-") if isinstance(pages, str) else pages
    doi = normalize_doi(work.get("doi"))
    kind = work.get("type", "unknown").casefold()
    if style == "apa7":
        display_year = year or "n.d."
        lead = f"{authors} ({display_year})." if authors else f"({display_year})."
        text = f"{lead} {title}.".strip()
        if container:
            text += f" *{container}*"
            if volume:
                text += f", *{volume}*"
            if issue:
                text += f"({issue})"
            if pages:
                text += f", {pages}"
            text += "."
        elif work.get("publisher"):
            text += f" {work['publisher']}."
        if doi:
            text += f" https://doi.org/{doi}"
        elif work.get("url"):
            text += f" {work['url']}"
        return re.sub(r"\s+", " ", text).strip()
    code = ("[J]" if any(x in kind for x in ("article", "journal")) else
            "[M]" if any(x in kind for x in ("book", "chapter")) else "[D]" if any(x in kind for x in ("thesis", "dissertation")) else
            "[R]" if "report" in kind else "[C]" if any(x in kind for x in ("conference", "inproceedings", "proceedings")) else
            "[EB/OL]" if any(x in kind for x in ("web", "online", "preprint")) else "[Z]")
    text = f"{authors}. " if authors else ""
    text += f"{title}{code}"
    if container:
        text += f". {container}"
    if year:
        text += f", {year}"
    if volume:
        text += f", {volume}"
    if issue:
        text += f"({issue})"
    if pages:
        text += f": {pages}"
    if work.get("publisher") and not container:
        text += f". {work['address'] + ': ' if work.get('address') else ''}{work['publisher']}"
    if work.get("url") and not doi:
        text += f". {work['url']}"
    if doi:
        text += f". DOI: {doi}"
    return text.rstrip(". ") + "."


def bibtex_key(work: dict[str, Any]) -> str:
    base = re.sub(r"[^A-Za-z0-9_:-]", "", first_author(work)) or "work"
    return f"{base}{work.get('year', '')}_{work['work_id']}"


def as_bibtex(works: list[dict[str, Any]]) -> str:
    entries = []
    for work in works:
        if work.get("legacy"):
            continue
        kind = work.get("type", "unknown").casefold()
        entry_type = ("article" if "article" in kind else "book" if kind == "book" else
                      "incollection" if "chapter" in kind else "inproceedings" if "conference" in kind else
                      "phdthesis" if "thesis" in kind else "techreport" if "report" in kind else "misc")
        container_field = "journal" if entry_type == "article" else "booktitle"
        fields = {"author": " and ".join(work.get("authors", [])), "title": work.get("title"),
                  "year": work.get("year"), container_field: work.get("container_title"),
                  "volume": work.get("volume"), "number": work.get("issue"),
                  "pages": work.get("pages"), "doi": work.get("doi"), "url": work.get("url"),
                  "publisher": work.get("publisher"), "abstract": work.get("abstract"),
                  "note": "Legacy/unresolved source type" if kind == "unknown" else ""}
        body = ",\n".join(f"  {k} = {{{str(v).replace('{', '').replace('}', '')}}}"
                           for k, v in fields.items() if v)
        entries.append(f"@{entry_type}{{{bibtex_key(work)},\n{body}\n}}")
    return "\n\n".join(entries) + ("\n" if entries else "")


def public_work(work: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in work.items() if k in {
        "work_id", "source_record_ids", "citation_keys", "source_files", "metadata_conflicts",
        "legacy", "formatted", *FIELDS}}
