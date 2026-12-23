#!/usr/bin/env python3
"""OOXML-native whole-deck template adaptation with dependency preservation.

The final package starts from the target template. Source slide/layout/master/theme
relationships are not retained for presentation slides; content dependencies are
copied recursively and reconciled. No high-level library rewrites the final deck.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import os
import posixpath
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable
from xml.etree import ElementTree as ET

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
NS = {"p": P, "a": A, "r": R, "rel": REL, "ct": CT, "p14": P14, "m": M}
for prefix, uri in (("p", P), ("a", A), ("r", R), ("p14", P14), ("m", M),
                    ("a14", "http://schemas.microsoft.com/office/drawing/2010/main"),
                    ("p15", "http://schemas.microsoft.com/office/powerpoint/2012/main"),
                    ("mc", "http://schemas.openxmlformats.org/markup-compatibility/2006")):
    ET.register_namespace(prefix, uri)
ET.register_namespace("", REL)

SLIDE_REL = R + "/slide"
LAYOUT_REL = R + "/slideLayout"
MASTER_REL = R + "/slideMaster"
THEME_REL = R + "/theme"
NOTES_MASTER_REL = R + "/notesMaster"
TITLE_TYPES = {"title", "ctrTitle"}
AUX_TYPES = {"ftr", "dt", "sldNum", "hdr"}
CONTENT_PH_TYPES = {"body", "obj", "subTitle", "pic", "tbl", "chart", "dgm", "media"}


def qn(uri: str, local: str) -> str:
    return "{%s}%s" % (uri, local)


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse(data: bytes) -> ET.Element:
    return ET.fromstring(data)


def xml_bytes(root: ET.Element) -> bytes:
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def content_types_bytes(root: ET.Element) -> bytes:
    """LibreOffice 24.2 rejects a prefixed Types root; emit the OPC default form."""
    ET.register_namespace("", CT)
    try:
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)
    finally:
        ET.register_namespace("", REL)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def rels_name(part: str) -> str:
    return posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")


def part_from_rels(name: str) -> str:
    if name == "_rels/.rels": return ""
    directory = posixpath.dirname(posixpath.dirname(name))
    return posixpath.join(directory, posixpath.basename(name)[:-5])


def resolve_target(source_part: str, target: str) -> str:
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    return posixpath.normpath(posixpath.join(posixpath.dirname(source_part), target))


def relative_target(source_part: str, target_part: str) -> str:
    return posixpath.relpath(target_part, posixpath.dirname(source_part))


def internal_relationships(files: dict[str, bytes], part: str) -> list[ET.Element]:
    name = rels_name(part)
    if name not in files:
        return []
    root = parse(files[name])
    return [x for x in root if local(x.tag) == "Relationship"]


def relationship_map(files: dict[str, bytes], part: str) -> dict[str, ET.Element]:
    return {x.get("Id", ""): x for x in internal_relationships(files, part)}


def related_part(files: dict[str, bytes], part: str, rel_type: str) -> str | None:
    for rel in internal_relationships(files, part):
        if rel.get("Type") == rel_type and rel.get("TargetMode") != "External":
            return resolve_target(part, rel.get("Target", ""))
    return None


def load_package(path: str | Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        bad = archive.testzip()
        if bad:
            raise ValueError("corrupt ZIP member in %s: %s" % (path, bad))
        return {name: archive.read(name) for name in archive.namelist() if not name.endswith("/")}


def save_package(path: str | Path, files: dict[str, bytes]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o600 << 16
            archive.writestr(info, files[name])
    with zipfile.ZipFile(tmp) as archive:
        bad = archive.testzip()
        if bad:
            raise ValueError("new package failed ZIP CRC check: " + bad)
    os.replace(tmp, target)


def slide_paths(files: dict[str, bytes]) -> list[str]:
    pres = parse(files["ppt/presentation.xml"])
    rels = relationship_map(files, "ppt/presentation.xml")
    result = []
    for node in pres.findall("p:sldIdLst/p:sldId", NS):
        rid = node.get(qn(R, "id"), "")
        rel = rels.get(rid)
        if rel is None or rel.get("TargetMode") == "External":
            raise ValueError("presentation has unresolved slide relationship " + rid)
        result.append(resolve_target("ppt/presentation.xml", rel.get("Target", "")))
    return result


def slide_size(files: dict[str, bytes]) -> tuple[int, int]:
    root = parse(files["ppt/presentation.xml"])
    size = root.find("p:sldSz", NS)
    if size is None:
        raise ValueError("presentation has no p:sldSz")
    return int(size.get("cx")), int(size.get("cy"))


def master_for_layout(files: dict[str, bytes], layout: str) -> str | None:
    return related_part(files, layout, MASTER_REL)


def theme_for_master(files: dict[str, bytes], master: str) -> str | None:
    return related_part(files, master, THEME_REL)


def layout_for_slide(files: dict[str, bytes], slide: str) -> str | None:
    return related_part(files, slide, LAYOUT_REL)


def _xfrm(shape: ET.Element) -> ET.Element | None:
    for path in ("p:spPr/a:xfrm", "p:xfrm", "p:grpSpPr/a:xfrm"):
        found = shape.find(path, NS)
        if found is not None:
            return found
    return None


def geometry(shape: ET.Element) -> tuple[int, int, int, int] | None:
    node = _xfrm(shape)
    if node is None:
        return None
    off, ext = node.find("a:off", NS), node.find("a:ext", NS)
    if off is None or ext is None:
        return None
    try:
        return tuple(int(v) for v in (off.get("x"), off.get("y"), ext.get("cx"), ext.get("cy")))
    except (TypeError, ValueError):
        return None


def set_geometry(shape: ET.Element, value: tuple[int, int, int, int]) -> None:
    node = _xfrm(shape)
    if node is None:
        if local(shape.tag) == "graphicFrame":
            node = ET.Element(qn(P, "xfrm"))
            shape.insert(1, node)
        else:
            sppr = shape.find("p:spPr", NS)
            if sppr is None:
                sppr = ET.SubElement(shape, qn(P, "spPr"))
            node = ET.Element(qn(A, "xfrm"))
            sppr.insert(0, node)
        ET.SubElement(node, qn(A, "off"))
        ET.SubElement(node, qn(A, "ext"))
    off, ext = node.find("a:off", NS), node.find("a:ext", NS)
    for key, val in zip(("x", "y", "cx", "cy"), value):
        (off if key in {"x", "y"} else ext).set(key, str(max(0, int(round(val)))))


def placeholder(shape: ET.Element) -> ET.Element | None:
    for nvpr in shape.findall(".//p:nvPr", NS):
        ph = nvpr.find("p:ph", NS)
        if ph is not None:
            return ph
    return None


def ph_type(shape: ET.Element) -> str:
    ph = placeholder(shape)
    return (ph.get("type") if ph is not None else None) or ("body" if ph is not None else "")


def shape_name_id(shape: ET.Element) -> tuple[str, str]:
    node = shape.find(".//p:cNvPr", NS)
    return ((node.get("name", "") if node is not None else ""),
            (node.get("id", "") if node is not None else ""))


def shape_text(shape: ET.Element) -> str:
    paragraphs = []
    for para in shape.findall(".//a:p", NS):
        text = "".join((t.text or "") for t in para.findall(".//a:t", NS))
        if text:
            paragraphs.append(text)
    return "\n".join(paragraphs)


def layout_placeholders(files: dict[str, bytes], layout: str) -> list[dict[str, Any]]:
    root = parse(files[layout])
    master = master_for_layout(files, layout)
    master_root = parse(files[master]) if master in files else None
    master_shapes = []
    if master_root is not None:
        master_shapes = list(master_root.findall("p:cSld/p:spTree/*", NS))
    result = []
    for shape in root.findall("p:cSld/p:spTree/p:sp", NS) + root.findall("p:cSld/p:spTree/p:pic", NS):
        ph = placeholder(shape)
        if ph is None:
            continue
        typ = ph_type(shape)
        idx = ph.get("idx")
        geo = geometry(shape)
        source = "layout"
        if geo is None:
            for candidate in master_shapes:
                mph = placeholder(candidate)
                if mph is None:
                    continue
                same = (idx is not None and mph.get("idx") == idx) or (idx is None and ph_type(candidate) == typ)
                if same:
                    geo = geometry(candidate)
                    source = "master"
                    if geo is not None:
                        break
        name, shape_id = shape_name_id(shape)
        result.append({"type": typ, "idx": idx, "geometry": geo, "geometry_source": source,
                       "name": name, "shape_id": shape_id, "element": shape})
    return result


def _overlap_area(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> int:
    """Return the actual intersection area of two EMU rectangles."""
    return max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])) * max(
        0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))


def layout_geometry_report(files: dict[str, bytes], layout: str,
                           page_size: tuple[int, int] | None = None) -> dict[str, Any]:
    """Independently inspect slot geometry before a source shape is reconnected.

    Placeholder type/idx identity, resolved layout/master geometry, slide bounds and
    pairwise slot collisions are all considered. Auxiliary date/footer slots are
    excluded from content collision checks but still must have valid geometry.
    """
    sw, sh = page_size or slide_size(files)
    phs = layout_placeholders(files, layout)
    errors: list[str] = []
    seen: set[tuple[str, str | None]] = set()
    for ph in phs:
        label = "%s/%s" % (ph["type"], ph["idx"])
        identity = (ph["type"], ph["idx"])
        if identity in seen and ph["type"] not in AUX_TYPES:
            errors.append("duplicate content placeholder " + label)
        seen.add(identity)
        geo = ph.get("geometry")
        if not geo:
            if ph["type"] not in AUX_TYPES:
                errors.append("unresolved placeholder geometry " + label)
            continue
        x, y, w, h = geo
        if w <= 0 or h <= 0:
            errors.append("non-positive placeholder geometry " + label)
        if x < 0 or y < 0 or x + w > sw or y + h > sh:
            errors.append("placeholder outside slide " + label)
    collisions = []
    content = [x for x in phs if x["type"] not in AUX_TYPES and x.get("geometry") and min(x["geometry"][2:]) > 0]
    for i, left in enumerate(content):
        for right in content[i + 1:]:
            intersection = _overlap_area(left["geometry"], right["geometry"])
            if not intersection:
                continue
            smaller = max(1, min(left["geometry"][2] * left["geometry"][3], right["geometry"][2] * right["geometry"][3]))
            ratio = intersection / smaller
            if ratio > 0.05:
                collisions.append({"left": [left["type"], left["idx"]], "right": [right["type"], right["idx"]],
                                   "intersection_over_smaller": round(ratio, 4)})
    if collisions:
        errors.append("overlapping content placeholders")
    return {"layout": layout, "feasible": not errors, "errors": errors,
            "placeholder_count": len(phs), "content_collisions": collisions,
            "placeholders": [{k: v for k, v in x.items() if k != "element"} for x in phs]}


def _shape_record(shape: ET.Element, z: int, inherited: tuple[int, int, int, int] | None = None) -> dict[str, Any]:
    name, sid = shape_name_id(shape)
    graphic = shape.find(".//a:graphicData", NS)
    uri = graphic.get("uri", "") if graphic is not None else ""
    return {"shape_id": sid, "name": name, "kind": local(shape.tag), "z_order": z,
            "placeholder_type": ph_type(shape), "placeholder_idx": (placeholder(shape).get("idx") if placeholder(shape) is not None else None),
            "geometry": geometry(shape) or inherited, "geometry_source": "direct" if geometry(shape) else ("layout/master" if inherited else "unresolved"),
            "text": shape_text(shape), "graphic_uri": uri,
            "is_table": uri.endswith("/table"), "is_chart": uri.endswith("/chart"),
            "has_formula": bool(shape.findall(".//m:oMath", NS) or shape.findall(".//m:oMathPara", NS))}


def inspect_slide(files: dict[str, bytes], slide: str) -> dict[str, Any]:
    root = parse(files[slide])
    layout = layout_for_slide(files, slide)
    inherited: list[dict[str, Any]] = layout_placeholders(files, layout) if layout in files else []
    records = []
    for z, shape in enumerate(root.findall("p:cSld/p:spTree/*", NS)):
        if local(shape.tag) in {"nvGrpSpPr", "grpSpPr"}:
            continue
        ph = placeholder(shape)
        geo = None
        if ph is not None:
            typ, idx = ph_type(shape), ph.get("idx")
            for candidate in inherited:
                if (idx is not None and candidate["idx"] == idx) or (idx is None and candidate["type"] == typ):
                    geo = candidate["geometry"]
                    break
        records.append(_shape_record(shape, z, geo))
    return {"part": slide, "layout": layout, "hidden": root.get("show") == "0",
            "name": root.find("p:cSld", NS).get("name", ""), "shapes": records,
            "has_notes": related_part(files, slide, R + "/notesSlide") is not None,
            "has_timing": root.find("p:timing", NS) is not None,
            "formula_count": len(root.findall(".//m:oMath", NS)),
            "formula_xml_node_count": len(root.findall(".//m:oMath", NS)) + len(root.findall(".//m:oMathPara", NS))}


def theme_record(files: dict[str, bytes], theme: str | None) -> dict[str, Any]:
    if theme not in files:
        return {}
    root = parse(files[theme])
    record: dict[str, Any] = {"part": theme, "name": root.get("name", ""), "colors": {}, "fonts": {}}
    scheme = root.find(".//a:clrScheme", NS)
    if scheme is not None:
        for child in scheme:
            color = next(iter(child), None)
            if color is not None:
                record["colors"][local(child.tag)] = color.get("val") or color.get("lastClr") or ""
    fonts = root.find(".//a:fontScheme", NS)
    if fonts is not None:
        for kind in ("majorFont", "minorFont"):
            node = fonts.find("a:" + kind, NS)
            if node is not None:
                record["fonts"][kind] = {local(x.tag): x.get("typeface", "") for x in node if local(x.tag) in {"latin", "ea", "cs"}}
    return record


def inventory(path: str | Path) -> dict[str, Any]:
    files = load_package(path)
    slides = slide_paths(files)
    sw, sh = slide_size(files)
    layouts = sorted(x for x in files if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", x))
    masters = sorted(x for x in files if re.fullmatch(r"ppt/slideMasters/slideMaster\d+\.xml", x))
    themes = sorted(x for x in files if re.fullmatch(r"ppt/theme/theme\d+\.xml", x))
    slide_records = []
    for index, slide in enumerate(slides, 1):
        record = inspect_slide(files, slide)
        layout = record["layout"]
        master = master_for_layout(files, layout) if layout else None
        record.update({"slide_number": index, "master": master,
                       "theme": theme_for_master(files, master) if master else None,
                       "layout_name": (parse(files[layout]).find("p:cSld", NS).get("name", "") if layout in files else "")})
        slide_records.append(record)
    layout_records = []
    for layout in layouts:
        master = master_for_layout(files, layout)
        layout_records.append({"part": layout, "name": parse(files[layout]).find("p:cSld", NS).get("name", ""),
                               "master": master, "theme": theme_for_master(files, master) if master else None,
                               "placeholders": [{k: v for k, v in ph.items() if k != "element"} for ph in layout_placeholders(files, layout)]})
    return {"path": str(path), "sha256": file_sha256(path), "slide_size": [sw, sh],
            "slide_count": len(slides), "slides": slide_records, "layouts": layout_records,
            "masters": masters, "themes": [theme_record(files, x) for x in themes],
            "parts": parts_baseline(files)}


def parts_baseline(files: dict[str, bytes]) -> list[dict[str, Any]]:
    content = parse(files["[Content_Types].xml"])
    overrides = {x.get("PartName", "").lstrip("/"): x.get("ContentType", "") for x in content if local(x.tag) == "Override"}
    defaults = {x.get("Extension", "").lower(): x.get("ContentType", "") for x in content if local(x.tag) == "Default"}
    records = []
    for name in sorted(files):
        if name == "[Content_Types].xml":
            continue
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        ctype = overrides.get(name) or defaults.get(ext, "")
        if name.endswith(".rels"): category = "relationships"
        elif re.fullmatch(r"ppt/slides/slide\d+\.xml", name): category = "slide"
        elif "/slideLayouts/" in name: category = "slideLayout"
        elif "/slideMasters/" in name: category = "slideMaster"
        elif "/theme/" in name: category = "theme"
        elif "/charts/" in name and "/embeddings/" not in name: category = "chart"
        elif "/diagrams/" in name: category = "smartart"
        elif "/notesSlides/" in name: category = "notes"
        elif "/media/" in name: category = "media"
        elif "/embeddings/" in name and ("spreadsheet" in ctype or ext in {"xlsx", "xls"}): category = "embedded_workbook"
        elif "/embeddings/" in name or "oleObject" in ctype: category = "ole_or_embedding"
        else: category = "other"
        records.append({"part": name, "sha256": sha256(files[name]), "bytes": len(files[name]),
                        "content_type": ctype, "category": category,
                        "has_formula": name.endswith(".xml") and (b"oMath" in files[name]),
                        "has_animation": name.endswith(".xml") and b":timing" in files[name]})
    return records


def _next_rid(rels: Iterable[ET.Element]) -> str:
    used = {x.get("Id", "") for x in rels}
    n = 1
    while "rId%d" % n in used:
        n += 1
    return "rId%d" % n


def _next_part(files: dict[str, bytes], desired: str) -> str:
    if desired not in files:
        return desired
    directory, base = posixpath.dirname(desired), posixpath.basename(desired)
    match = re.match(r"^(.*?)(\d+)(\.[^.]+)?$", base)
    if match:
        prefix, _, ext = match.groups()
        ext = ext or ""
    else:
        stem, dot, ext0 = base.rpartition(".")
        prefix, ext = (stem, "." + ext0) if dot else (base, "")
    n = 1
    while True:
        candidate = posixpath.join(directory, "%s%d%s" % (prefix, n, ext))
        if candidate not in files:
            return candidate
        n += 1


def _new_rel(rel_id: str, typ: str, target: str, external: bool = False) -> ET.Element:
    node = ET.Element(qn(REL, "Relationship"), {"Id": rel_id, "Type": typ, "Target": target})
    if external:
        node.set("TargetMode", "External")
    return node


def _set_ph(shape: ET.Element, target: dict[str, Any]) -> None:
    nvpr = shape.find(".//p:nvPr", NS)
    if nvpr is None:
        return
    for old in list(nvpr.findall("p:ph", NS)):
        nvpr.remove(old)
    attrs = {}
    if target.get("type") and target["type"] != "body":
        attrs["type"] = target["type"]
    if target.get("idx") is not None:
        attrs["idx"] = str(target["idx"])
    nvpr.insert(0, ET.Element(qn(P, "ph"), attrs))


def _remove_direct_xfrm(shape: ET.Element) -> None:
    node = _xfrm(shape)
    if node is None:
        return
    parent_paths = [("p:spPr", node), ("p:grpSpPr", node)]
    for path, wanted in parent_paths:
        parent = shape.find(path, NS)
        if parent is not None and wanted in list(parent):
            parent.remove(wanted)
            return
    if local(shape.tag) == "graphicFrame" and node in list(shape):
        shape.remove(node)


def _remove_child(parent: ET.Element, child: ET.Element) -> None:
    if child in list(parent):
        parent.remove(child)


def _clean_text_format(slide_root: ET.Element) -> dict[str, int]:
    """Remove source font and absolute RGB text overrides; keep semantic bold/italic/baseline."""
    counts = defaultdict(int)
    for tag in ("rPr", "defRPr", "endParaRPr"):
        for prop in slide_root.findall(".//a:" + tag, NS):
            for child in list(prop):
                if local(child.tag) in {"latin", "ea", "cs", "sym"}:
                    prop.remove(child); counts["typeface_elements_removed"] += 1
                elif local(child.tag) in {"solidFill", "gradFill", "pattFill"}:
                    # Absolute source colors would bypass the target theme. Highlight is retained.
                    if child.find(".//a:srgbClr", NS) is not None or local(child.tag) != "solidFill":
                        prop.remove(child); counts["text_fill_overrides_removed"] += 1
            prop.attrib.pop("typeface", None)
    for node in slide_root.findall(".//a:rPr//a:srgbClr", NS) + slide_root.findall(".//a:defRPr//a:srgbClr", NS):
        counts["residual_text_rgb"] += 1
    return dict(counts)


def _body_pr(shape: ET.Element) -> ET.Element | None:
    tx = shape.find("p:txBody", NS)
    if tx is None:
        return None
    body = tx.find("a:bodyPr", NS)
    if body is None:
        body = ET.Element(qn(A, "bodyPr")); tx.insert(0, body)
    return body


def _tighten_paragraphs(shape: ET.Element) -> None:
    body = _body_pr(shape)
    if body is not None:
        for child in list(body):
            if local(child.tag) in {"normAutofit", "spAutoFit", "noAutofit"}:
                body.remove(child)
        ET.SubElement(body, qn(A, "noAutofit"))
        body.set("wrap", "square")
    for para in shape.findall(".//a:p", NS):
        ppr = para.find("a:pPr", NS)
        if ppr is None:
            ppr = ET.Element(qn(A, "pPr")); para.insert(0, ppr)
        for tag, val in (("lnSpc", ("spcPct", "100000")), ("spcBef", ("spcPts", "0")), ("spcAft", ("spcPts", "0"))):
            old = ppr.find("a:" + tag, NS)
            if old is not None:
                ppr.remove(old)
            holder = ET.Element(qn(A, tag)); ET.SubElement(holder, qn(A, val[0]), {"val": val[1]})
            ppr.insert(0, holder)


def _text_units(text: str) -> float:
    units = 0.0
    for char in text:
        code = ord(char)
        if char == "\n": continue
        if char.isspace(): units += 0.32
        elif 0x2E80 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF: units += 1.0
        elif char.isupper() or char.isdigit(): units += 0.58
        else: units += 0.48
    return max(units, 0.5)


def _default_size(shape: ET.Element, mapped_type: str = "") -> float:
    sizes = []
    for prop in shape.findall(".//a:rPr", NS) + shape.findall(".//a:defRPr", NS):
        if prop.get("sz"):
            try: sizes.append(int(prop.get("sz")) / 100)
            except ValueError: pass
    if sizes:
        return max(8.0, sum(sizes) / len(sizes))
    return 28.0 if mapped_type in TITLE_TYPES else 18.0


def _set_text_size(shape: ET.Element, size_pt: float) -> None:
    props = shape.findall(".//a:rPr", NS) + shape.findall(".//a:defRPr", NS) + shape.findall(".//a:endParaRPr", NS)
    for run in shape.findall(".//a:r", NS):
        prop = run.find("a:rPr", NS)
        if prop is None:
            prop = ET.Element(qn(A, "rPr")); run.insert(0, prop)
        props.append(prop)
    for prop in props:
        prop.set("sz", str(int(round(size_pt * 100))))


def _clear_direct_sizes(shape: ET.Element) -> None:
    for prop in shape.findall(".//a:rPr", NS) + shape.findall(".//a:defRPr", NS) + shape.findall(".//a:endParaRPr", NS):
        prop.attrib.pop("sz", None)


def _fit_text(shape: ET.Element, geo: tuple[int, int, int, int] | None, role: str,
              min_sizes: dict[str, float]) -> dict[str, Any]:
    if not geo or not shape_text(shape):
        return {"estimated": False}
    _tighten_paragraphs(shape)
    original = _default_size(shape, role)
    size_class = "title" if role in TITLE_TYPES else role
    min_size = float(min_sizes.get(size_class, min_sizes.get("body", 16)))
    size = max(original, min_size)
    table = shape.find(".//a:tbl", NS)
    if table is not None:
        # Table text is column-parallel, not one vertical list of all cells.
        widths = [int(x.get("w", "0")) / 12700.0 for x in table.findall("a:tblGrid/a:gridCol", NS)]
        rows = table.findall("a:tr", NS)
        def required_table(pt: float) -> tuple[int, float]:
            total_lines, needed_height = 0, 0.0
            for row in rows:
                row_lines = 1
                for index, cell in enumerate(row.findall("a:tc", NS)):
                    width = max(8.0, (widths[index] if index < len(widths) else geo[2] / 12700.0) - 8.0)
                    paragraphs = ["".join((t.text or "") for t in p.findall(".//a:t", NS)) for p in cell.findall(".//a:p", NS)]
                    cell_lines = sum(max(1, math.ceil(_text_units(text) * pt / width)) for text in paragraphs if text)
                    row_lines = max(row_lines, cell_lines)
                total_lines += row_lines
                current_height = int(row.get("h", "0")) / 12700.0
                needed_height += max(current_height, row_lines * pt * 1.18 + 4.0)
            return total_lines, needed_height
        required = required_table
        height_pt = max(12.0, geo[3] / 12700.0)
    else:
        width_pt = max(12.0, geo[2] / 12700.0 - 14.0)
        height_pt = max(12.0, geo[3] / 12700.0 - 8.0)
        paragraphs = [p for p in shape_text(shape).split("\n") if p.strip()] or [""]
        def required(pt: float) -> tuple[int, float]:
            lines = 0
            for paragraph in paragraphs:
                lines += max(1, math.ceil(_text_units(paragraph) * pt / width_pt))
            return lines, lines * pt * 1.18 + max(0, len(paragraphs) - 1) * 1.5
    lines, needed = required(size)
    while needed > height_pt and size > min_size + 0.01:
        size = max(min_size, size - 1.0)
        lines, needed = required(size)
    if role in TITLE_TYPES and table is None:
        # Titles use the normalized 100% line spacing above; body/table estimates
        # retain the more conservative 1.18 leading factor.
        lines, needed = required(size)
        needed = lines * size + max(0, len(paragraphs) - 1) * 1.5
    # Direct point size is an explicit layout decision; font family and text color
    # remain target-theme/layout inherited. This avoids both oversized master text
    # and silent auto-shrink while preserving scientific bold/italic/baseline.
    _set_text_size(shape, size)
    return {"estimated": True, "original_size_pt": original, "effective_size_pt_estimate": size,
            "minimum_size_pt": min_size, "estimated_lines": lines, "estimated_height_pt": round(needed, 2),
            "available_height_pt": round(height_pt, 2), "overflow_risk": needed > height_pt + 0.5,
            "direct_size_exception": True, "size_reason": "explicit readable layout fit; never below the case minimum",
            "method": "row/column-aware table estimate" if table is not None else "character-weight estimate after wrapping and paragraph-spacing normalization; not a rendered measurement"}


def _element_fingerprint(node: ET.Element) -> Any:
    return (local(node.tag), tuple(sorted(node.attrib.items())), node.text or "",
            tuple(_element_fingerprint(x) for x in node))


@dataclass
class AdaptResult:
    page_records: list[dict[str, Any]]
    changes: list[dict[str, Any]]
    warnings: list[str]
    dependency_records: list[dict[str, Any]]
    final_inventory: dict[str, Any]


class Adapter:
    def __init__(self, source_path: str | Path, template_path: str | Path, plan: dict[str, Any] | None = None):
        self.source_path, self.template_path = str(source_path), str(template_path)
        self.source = load_package(source_path)
        self.target = load_package(template_path)
        self.plan = plan or {}
        self.mapping: dict[str, str] = {}
        self.part_origin: dict[str, str] = {}
        self.copied_raw: dict[str, bytes] = {}
        self.copying: set[str] = set()
        self.warnings: list[str] = []
        self.changes: list[dict[str, Any]] = []
        self.target_slides_removed = slide_paths(self.target)
        self.target_layouts = sorted(x for x in self.target if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", x))
        if not self.target_layouts:
            raise ValueError("target template contains no slide layouts")
        self.source_slides = slide_paths(self.source)
        self.expected_count = self._expected_count()
        if self.expected_count is not None and self.expected_count != len(self.source_slides):
            self.warnings.append("source slide count %d differs from frozen required count %d; no pages were added or deleted" % (len(self.source_slides), self.expected_count))
        case = self.plan.get("case", {})
        if isinstance(case, dict):
            if case.get("audience") and self.plan.get("audience") and case.get("audience") != self.plan.get("audience"):
                self.warnings.append("planned audience differs from the frozen case audience")
            frozen_minutes = case.get("total_minutes", case.get("total_time_minutes"))
            if frozen_minutes is not None and self.plan.get("total_minutes") is not None and float(frozen_minutes) != float(self.plan.get("total_minutes")):
                self.warnings.append("planned total time differs from the frozen case duration")
        if self.plan.get("total_minutes") is not None and float(self.plan.get("total_minutes")) <= 0:
            self.warnings.append("planned total time must be positive")
        self.target_notes_master = related_part(self.target, "ppt/presentation.xml", NOTES_MASTER_REL)
        self.target_ct = parse(self.target["[Content_Types].xml"])
        for node in self.target_ct:
            if local(node.tag) == "Override" and node.get("PartName") == "/ppt/presentation.xml" and "template.main" in node.get("ContentType", ""):
                node.set("ContentType", "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml")
                self.changes.append({"operation": "convert_potx_main_content_type", "reason": "final artifact is an editable presentation, not a template file"})
        self.source_ct = parse(self.source["[Content_Types].xml"])
        self.source_ct_overrides = {x.get("PartName", "").lstrip("/"): x.get("ContentType", "") for x in self.source_ct if local(x.tag) == "Override"}
        self.source_ct_defaults = {x.get("Extension", "").lower(): x.get("ContentType", "") for x in self.source_ct if local(x.tag) == "Default"}

    def _expected_count(self) -> int | None:
        value = self.plan.get("exact_slide_count")
        if value is not None:
            return int(value)
        def walk(node: Any) -> int | None:
            if isinstance(node, dict):
                for key in ("exact_slide_count", "exact_page_count", "slide_count", "page_count"):
                    if isinstance(node.get(key), int): return node[key]
                for child in node.values():
                    found = walk(child)
                    if found is not None: return found
            elif isinstance(node, list):
                for child in node:
                    found = walk(child)
                    if found is not None: return found
            return None
        return walk(self.plan.get("case", {}))

    def _target_layout_name(self, part: str) -> str:
        return parse(self.target[part]).find("p:cSld", NS).get("name", "")

    def _choose_layout(self, source_slide: str, number: int) -> tuple[str, str]:
        if not hasattr(self, "layout_diagnostics"):
            self.layout_diagnostics = {}
        page_size = slide_size(self.target)
        reports = {layout: layout_geometry_report(self.target, layout, page_size) for layout in self.target_layouts}
        explicit = (self.plan.get("slide_layout_map") or {}).get(str(number)) or (self.plan.get("slide_layout_map") or {}).get(source_slide)
        if explicit:
            for layout in self.target_layouts:
                if explicit in {layout, self._target_layout_name(layout)}:
                    self.layout_diagnostics[str(number)] = reports[layout]
                    if reports[layout]["feasible"]:
                        return layout, "explicit plan; placeholder type/idx, bounds and overlap checks passed"
                    self.warnings.append("slide %d requested geometrically infeasible layout %r: %s; compatible fallback selected" %
                                         (number, explicit, "; ".join(reports[layout]["errors"])))
                    break
            else:
                self.warnings.append("slide %d requested missing layout %r; compatible fallback selected" % (number, explicit))
        src = inspect_slide(self.source, source_slide)
        src_layout = src.get("layout")
        src_layout_name = ""
        if src_layout in self.source:
            src_layout_name = parse(self.source[src_layout]).find("p:cSld", NS).get("name", "").lower()
        source_types = [s["placeholder_type"] for s in src["shapes"] if s["placeholder_type"]]
        source_body = [s for s in src["shapes"] if s["text"] and s["placeholder_type"] not in TITLE_TYPES | AUX_TYPES]
        pictures = [s for s in src["shapes"] if s["kind"] == "pic"]
        charts = [s for s in src["shapes"] if s.get("is_chart")]
        tables = [s for s in src["shapes"] if s.get("is_table")]
        substantive_text = [s for s in source_body if s["placeholder_type"] in {"body", "obj"} or
                            (not s["placeholder_type"] and len(source_body) == 1 and not pictures and not charts and not tables)]
        required = (["title"] if any(t in TITLE_TYPES for t in source_types) else [])
        required += ["subTitle"] * sum(t == "subTitle" for t in source_types)
        required += ["body"] * len(substantive_text) + ["pic"] * len(pictures) + ["chart"] * len(charts) + ["tbl"] * len(tables)

        def accepts(slot: str, role: str) -> bool:
            if role == "title": return slot in TITLE_TYPES
            if role == "subTitle": return slot == "subTitle"
            if role == "body": return slot in {"body", "obj"}
            if role == "pic": return slot in {"pic", "obj"}
            if role == "chart": return slot in {"chart", "obj"}
            if role == "tbl": return slot in {"tbl", "obj"}
            return False

        best = None
        for layout in self.target_layouts:
            name = self._target_layout_name(layout).lower()
            phs = layout_placeholders(self.target, layout)
            report = reports[layout]
            types = [p["type"] for p in phs]
            available = [p["type"] for p in phs if p["type"] not in AUX_TYPES and p.get("geometry")]
            unmatched = []
            # Actual bipartite greedy matching by semantic slot type, not just a count of placeholders.
            for role in required:
                match = next((i for i, slot in enumerate(available) if accepts(slot, role)), None)
                if match is None: unmatched.append(role)
                else: available.pop(match)
            score = 4.0 * (len(required) - len(unmatched)) - 9.0 * len(unmatched)
            if number == 1 and ({"ctrTitle", "subTitle"} & set(types) or "title slide" in name or "cover" in name): score += 8
            if any(x in src_layout_name for x in ("section", "divider")) and ("section" in name or not any(t in CONTENT_PH_TYPES for t in types)): score += 6
            if "content" in name and substantive_text: score += 3
            if "section" in name and not any(x in src_layout_name for x in ("section", "divider")): score -= 3
            if not required and not any(t in CONTENT_PH_TYPES for t in types): score += 2
            if "blank" in name and required: score -= 4
            if not report["feasible"]: score -= 100 + 10 * len(report["errors"])
            report["required_roles"] = required
            report["unmatched_roles"] = unmatched
            report["semantic_score"] = score
            candidate = (1 if report["feasible"] else 0, score, -len(unmatched), -len(phs), layout)
            if best is None or candidate > best[0]: best = (candidate, layout)
        chosen = best[1] if best else self.target_layouts[0]
        self.layout_diagnostics[str(number)] = reports[chosen]
        reason = "semantic placeholder matching + geometry feasibility (type/idx, bounds, overlap)"
        if reports[chosen]["unmatched_roles"]:
            reason += "; independent-shape fallback required for " + ",".join(reports[chosen]["unmatched_roles"])
        if not layout_placeholders(self.target, chosen):
            reason += "; target has no placeholders, ordinary-shape fallback recorded"
        return chosen, reason

    def _ensure_content_type(self, source_part: str, target_part: str) -> None:
        ctype = self.source_ct_overrides.get(source_part)
        if ctype is None:
            ext = source_part.rsplit(".", 1)[-1].lower() if "." in source_part else ""
            ctype = self.source_ct_defaults.get(ext)
        if not ctype:
            return
        for node in self.target_ct:
            if local(node.tag) == "Override" and node.get("PartName") == "/" + target_part:
                node.set("ContentType", ctype); return
        ET.SubElement(self.target_ct, qn(CT, "Override"), {"PartName": "/" + target_part, "ContentType": ctype})

    def _copy_part(self, source_part: str, desired: str | None = None) -> str:
        if source_part in self.mapping:
            return self.mapping[source_part]
        if source_part not in self.source:
            raise ValueError("missing source relationship target " + source_part)
        target_part = _next_part(self.target, desired or source_part)
        self.mapping[source_part] = target_part
        self.part_origin[target_part] = source_part
        self.target[target_part] = self.source[source_part]
        self.copied_raw[target_part] = self.source[source_part]
        self._ensure_content_type(source_part, target_part)
        if source_part in self.copying:
            return target_part
        self.copying.add(source_part)
        source_rels = internal_relationships(self.source, source_part)
        if source_rels or rels_name(source_part) in self.source:
            new_rels = ET.Element(qn(REL, "Relationships"))
            for rel in source_rels:
                cloned = copy.deepcopy(rel)
                if rel.get("TargetMode") != "External":
                    old_target = resolve_target(source_part, rel.get("Target", ""))
                    if rel.get("Type") == SLIDE_REL and old_target in self.mapping:
                        new_target = self.mapping[old_target]
                    elif rel.get("Type") == NOTES_MASTER_REL and self.target_notes_master:
                        new_target = self.target_notes_master
                    else:
                        new_target = self._copy_part(old_target)
                    cloned.set("Target", relative_target(target_part, new_target))
                new_rels.append(cloned)
            self.target[rels_name(target_part)] = xml_bytes(new_rels)
        self.copying.discard(source_part)
        return target_part

    def _remove_target_slides(self) -> tuple[ET.Element, ET.Element]:
        pres = parse(self.target["ppt/presentation.xml"])
        relroot = parse(self.target[rels_name("ppt/presentation.xml")])
        for rel in list(relroot):
            if rel.get("Type") == SLIDE_REL:
                target_part = resolve_target("ppt/presentation.xml", rel.get("Target", ""))
                relroot.remove(rel)
                self.target.pop(target_part, None)
                self.target.pop(rels_name(target_part), None)
        lst = pres.find("p:sldIdLst", NS)
        if lst is None:
            lst = ET.Element(qn(P, "sldIdLst"))
            # Insert before sldSz when possible, respecting the presentation sequence.
            size = pres.find("p:sldSz", NS)
            pres.insert(list(pres).index(size) if size is not None else len(pres), lst)
        else:
            for child in list(lst): lst.remove(child)
        self.changes.append({"operation": "remove_template_sample_slides", "count": len(self.target_slides_removed),
                             "reason": "target masters/layouts/themes are retained; template sample pages are not source content"})
        return pres, relroot

    def _copy_sections(self, source_id_map: dict[int, int]) -> None:
        source_pres = parse(self.source["ppt/presentation.xml"])
        target_pres = parse(self.target["ppt/presentation.xml"])
        source_ext = source_pres.find("p:extLst", NS)
        if source_ext is None: return
        section_exts = [x for x in source_ext if local(x.tag) == "ext" and x.find(".//p14:sectionLst", NS) is not None]
        if not section_exts: return
        target_ext = target_pres.find("p:extLst", NS)
        if target_ext is None:
            target_ext = ET.SubElement(target_pres, qn(P, "extLst"))
        for old in list(target_ext):
            if old.find(".//p14:sectionLst", NS) is not None: target_ext.remove(old)
        for ext in section_exts:
            cloned = copy.deepcopy(ext)
            for sid in cloned.findall(".//p14:sldId", NS):
                val = sid.get("val")
                if val and val.isdigit() and int(val) in source_id_map:
                    sid.set("val", str(source_id_map[int(val)]))
                elif val:
                    self.warnings.append("section references unknown source slide id " + val)
            target_ext.append(cloned)
        self.target["ppt/presentation.xml"] = xml_bytes(target_pres)
        self.changes.append({"operation": "preserve_sections", "count": len(section_exts)})

    def adapt(self, output_path: str | Path) -> AdaptResult:
        resolved_output = Path(output_path).resolve()
        if resolved_output in {Path(self.source_path).resolve(), Path(self.template_path).resolve()}:
            raise ValueError("refusing to overwrite the read-only source deck or target template")
        # Preallocate all slide names so hyperlinks and notes back-references cannot recurse.
        for n, src in enumerate(self.source_slides, 1):
            self.mapping[src] = "ppt/slides/slide%d.xml" % n
        pres, relroot = self._remove_target_slides()
        page_records = []
        source_id_map: dict[int, int] = {}
        source_pres = parse(self.source["ppt/presentation.xml"])
        source_slide_ids = source_pres.findall("p:sldIdLst/p:sldId", NS)
        existing_ids = [int(x.get("id")) for x in source_slide_ids if (x.get("id") or "").isdigit()]
        next_id = max([255] + existing_ids) + 1
        sw, sh = slide_size(self.source)
        tw, th = slide_size(self.target)
        for number, (source_slide, target_slide) in enumerate(zip(self.source_slides, [self.mapping[x] for x in self.source_slides]), 1):
            source_root = parse(self.source[source_slide])
            source_inspect = inspect_slide(self.source, source_slide)
            target_layout, layout_reason = self._choose_layout(source_slide, number)
            target_master = master_for_layout(self.target, target_layout)
            target_theme = theme_for_master(self.target, target_master) if target_master else None
            # Raw content is copied first; only this slide XML is semantically rewritten.
            self.target[target_slide] = self.source[source_slide]
            self.part_origin[target_slide] = source_slide
            self._ensure_content_type(source_slide, target_slide)
            source_rels = internal_relationships(self.source, source_slide)
            new_rels = ET.Element(qn(REL, "Relationships"))
            source_layout = layout_for_slide(self.source, source_slide)
            for rel in source_rels:
                cloned = copy.deepcopy(rel)
                if rel.get("TargetMode") != "External":
                    old_target = resolve_target(source_slide, rel.get("Target", ""))
                    if rel.get("Type") == LAYOUT_REL:
                        new_target = target_layout
                    elif rel.get("Type") == SLIDE_REL:
                        new_target = self.mapping.get(old_target) or self._copy_part(old_target)
                    else:
                        new_target = self._copy_part(old_target)
                    cloned.set("Target", relative_target(target_slide, new_target))
                new_rels.append(cloned)
            if not any(x.get("Type") == LAYOUT_REL for x in new_rels):
                new_rels.append(_new_rel(_next_rid(new_rels), LAYOUT_REL, relative_target(target_slide, target_layout)))
            self.target[rels_name(target_slide)] = xml_bytes(new_rels)
            # Target background/master display and target color map replace source template-level overrides.
            c_sld = source_root.find("p:cSld", NS)
            bg = c_sld.find("p:bg", NS) if c_sld is not None else None
            background_removed = False
            if bg is not None and number not in set(self.plan.get("preserve_background_slides", [])):
                c_sld.remove(bg); background_removed = True
            source_root.set("showMasterSp", "1")
            clr = source_root.find("p:clrMapOvr", NS)
            if clr is not None: source_root.remove(clr)
            clr = ET.SubElement(source_root, qn(P, "clrMapOvr")); ET.SubElement(clr, qn(A, "useMasterMapping"))
            clean_counts = _clean_text_format(source_root)
            target_phs = layout_placeholders(self.target, target_layout)
            available = list(target_phs)
            shapes = [x for x in source_root.findall("p:cSld/p:spTree/*", NS) if local(x.tag) not in {"nvGrpSpPr", "grpSpPr"}]
            shape_by_id = {shape_name_id(x)[1]: x for x in shapes}
            mapped_ids = set()
            mappings = []
            # Greedy role mapping with one target placeholder per shape. Ordinary labels
            # beside figures/charts are not promoted to body placeholders by default.
            ordinary_text_shapes = [x for x in shapes if not ph_type(x) and shape_text(x)]
            has_nontext_objects = any(local(x.tag) in {"pic", "graphicFrame", "grpSp"} for x in shapes)
            explicit_shape_map = (self.plan.get("shape_placeholder_map") or {}).get(str(number), {})
            priority = sorted(shapes, key=lambda x: (0 if ph_type(x) in TITLE_TYPES else 1 if ph_type(x) == "subTitle" else 2))
            for shape in priority:
                typ = ph_type(shape)
                if typ in AUX_TYPES or local(shape.tag) == "pic":
                    continue
                is_title = typ in TITLE_TYPES
                forced = None
                forced_spec = explicit_shape_map.get(shape_name_id(shape)[1]) or explicit_shape_map.get(shape_name_id(shape)[0])
                if forced_spec is not None:
                    for candidate in target_phs:
                        if forced_spec in {candidate["idx"], candidate["type"], candidate["name"], str(candidate["idx"])}:
                            forced = candidate; break
                    if forced is None:
                        self.warnings.append("slide %d shape %s requested missing target placeholder %r" % (number, shape_name_id(shape)[1], forced_spec))
                if not typ and shape_text(shape):
                    geo = geometry(shape)
                    if (forced and forced["type"] in TITLE_TYPES) or (geo and geo[1] < sh * 0.22 and len(shape_text(shape)) < 300):
                        typ = "title"; is_title = True
                    elif forced or (len(ordinary_text_shapes) == 1 and not has_nontext_objects):
                        typ = forced["type"] if forced else "body"
                    else:
                        continue
                if not typ and not forced:
                    continue
                if forced:
                    is_title = forced["type"] in TITLE_TYPES
                candidates = []
                for ph in available:
                    if forced is not None and ph is not forced: continue
                    if ph in [m["target_placeholder"] for m in mappings]: continue
                    compatible = (ph["type"] in TITLE_TYPES) if is_title else (ph["type"] == "subTitle" if typ == "subTitle" else ph["type"] in CONTENT_PH_TYPES)
                    if compatible:
                        score = 2 if ph["type"] == typ else 0
                        old_ph = placeholder(shape)
                        if old_ph is not None and old_ph.get("idx") is not None and old_ph.get("idx") == ph["idx"]: score += 3
                        candidates.append((score, ph))
                if not candidates:
                    continue
                target_ph = max(candidates, key=lambda x: x[0])[1]
                _set_ph(shape, target_ph)
                _remove_direct_xfrm(shape)
                mapped_ids.add(shape_name_id(shape)[1])
                role = target_ph["type"]
                applied_geometry = target_ph["geometry"]
                geometry_source = target_ph["geometry_source"]
                fit = _fit_text(shape, applied_geometry, role, self.plan.get("minimum_font_sizes", {}))
                if fit.get("overflow_risk") and role in TITLE_TYPES and applied_geometry:
                    # Use only actually free vertical gap before the next content slot;
                    # never enlarge through a body slot or beyond the slide.
                    next_tops = [p["geometry"][1] for p in target_phs if p.get("geometry") and p is not target_ph and
                                 p["type"] not in AUX_TYPES | TITLE_TYPES and p["geometry"][1] >= applied_geometry[1] + applied_geometry[3]]
                    if next_tops:
                        expanded_height = min(next_tops) - applied_geometry[1] - int(th * 0.002)
                        expanded_height = min(expanded_height, th - applied_geometry[1])
                        if expanded_height > applied_geometry[3]:
                            applied_geometry = (applied_geometry[0], applied_geometry[1], applied_geometry[2], expanded_height)
                            set_geometry(shape, applied_geometry)
                            geometry_source = "direct title expansion into measured free gap before next target slot"
                            fit = _fit_text(shape, applied_geometry, role, self.plan.get("minimum_font_sizes", {}))
                mappings.append({"source_shape_id": shape_name_id(shape)[1], "source_role": typ,
                                 "target_placeholder": target_ph, "target_layout": target_layout,
                                 "applied_geometry": list(applied_geometry) if applied_geometry else None,
                                 "format_source": "target layout placeholder + target master txStyles + target theme",
                                 "geometry_source": geometry_source, "text_fit": fit})
                if fit.get("overflow_risk"):
                    self.warnings.append("slide %d shape %s retains estimated text overflow at minimum readable size" % (number, shape_name_id(shape)[1]))
            # Re-flow every remaining object into its own target cell. Never apply a
            # single source-group scale after reconnecting a different target layout.
            remaining = [x for x in shapes if shape_name_id(x)[1] not in mapped_ids and ph_type(x) not in AUX_TYPES]
            used_placeholders = {id(m["target_placeholder"]) for m in mappings}
            content_geos = [p["geometry"] for p in target_phs if p["type"] in CONTENT_PH_TYPES and p["geometry"] and id(p) not in used_placeholders]
            if content_geos:
                tx0 = min(g[0] for g in content_geos); ty0 = min(g[1] for g in content_geos)
                tx1 = max(g[0] + g[2] for g in content_geos); ty1 = max(g[1] + g[3] for g in content_geos)
                target_box = (tx0, ty0, tx1 - tx0, ty1 - ty0)
            else:
                occupied = [p["geometry"] for p in target_phs if p["type"] not in AUX_TYPES and p["geometry"] and id(p) in used_placeholders]
                occupied += [p["geometry"] for p in target_phs if p["type"] in TITLE_TYPES and p["geometry"]]
                y = max((g[1] + g[3] for g in occupied), default=int(th * 0.18)) + int(th * 0.025)
                target_box = (int(tw * 0.06), y, int(tw * 0.88), int(th * 0.94) - y)
            geometry_records = []
            resolved = []
            for shape in remaining:
                old = geometry(shape)
                if old is None:
                    sid = shape_name_id(shape)[1]
                    old = next((s["geometry"] for s in source_inspect["shapes"] if s["shape_id"] == sid), None)
                if old is None or min(old[2:]) <= 0:
                    self.warnings.append("slide %d shape %s has no resolvable positive geometry" % (number, shape_name_id(shape)[1]))
                    continue
                resolved.append((shape, tuple(old)))
            if resolved and (target_box[2] <= 1000 or target_box[3] <= 1000):
                raise ValueError("slide %d has remaining objects but no positive geometrically feasible target content region" % number)
            # Preserve source reading rows, but compute each target rectangle and scale independently.
            rows: list[list[tuple[ET.Element, tuple[int, int, int, int]]]] = []
            for item in sorted(resolved, key=lambda x: (x[1][1] + x[1][3] / 2, x[1][0])):
                shape, old = item
                center = old[1] + old[3] / 2
                if rows:
                    row_geos = [x[1] for x in rows[-1]]
                    row_center = sum(g[1] + g[3] / 2 for g in row_geos) / len(row_geos)
                    tolerance = max(old[3], max(g[3] for g in row_geos)) * 0.55
                    if abs(center - row_center) <= tolerance:
                        rows[-1].append(item)
                        rows[-1].sort(key=lambda x: x[1][0])
                        continue
                rows.append([item])
            if rows:
                gap_y = min(int(th * 0.015), int(target_box[3] * 0.04 / len(rows)))
                usable_h = target_box[3] - gap_y * (len(rows) - 1)
                weights = [max(g[3] for _, g in row) for row in rows]
                total_weight = max(1, sum(weights))
                cursor_y = target_box[1]
                for row_index, row in enumerate(rows):
                    row_h = usable_h if row_index == len(rows) - 1 else int(usable_h * weights[row_index] / total_weight)
                    # Give the final row all rounding remainder so no cell crosses the target box.
                    if row_index == len(rows) - 1:
                        row_h = target_box[1] + target_box[3] - cursor_y
                    gap_x = min(int(tw * 0.01), int(target_box[2] * 0.03 / max(1, len(row))))
                    cell_w = int((target_box[2] - gap_x * (len(row) - 1)) / len(row))
                    for column, (shape, old) in enumerate(row):
                        cell_x = target_box[0] + column * (cell_w + gap_x)
                        if column == len(row) - 1:
                            cell_w = target_box[0] + target_box[2] - cell_x
                        cell = (cell_x, cursor_y, cell_w, row_h)
                        is_text_only = bool(shape_text(shape)) and local(shape.tag) == "sp" and not shape.findall(".//a:tbl", NS)
                        if is_text_only:
                            # Text frames may change aspect to wrap; scientific text itself is unchanged.
                            new = cell
                            scale = min(cell[2] / old[2], cell[3] / old[3])
                        else:
                            # Each picture/chart/table gets its own contain scale and remains centered in its cell.
                            scale = max(0.01, min(cell[2] / old[2], cell[3] / old[3], 1.5))
                            width, height = old[2] * scale, old[3] * scale
                            new = (cell[0] + (cell[2] - width) / 2, cell[1] + (cell[3] - height) / 2, width, height)
                        set_geometry(shape, new)
                        if local(shape.tag) == "graphicFrame":
                            for col in shape.findall(".//a:tbl/a:tblGrid/a:gridCol", NS):
                                if col.get("w"): col.set("w", str(max(1, int(int(col.get("w")) * scale))))
                            for tr in shape.findall(".//a:tbl/a:tr", NS):
                                if tr.get("h"): tr.set("h", str(max(1, int(int(tr.get("h")) * scale))))
                        fit_role = "table" if local(shape.tag) == "graphicFrame" and shape.find(".//a:tbl", NS) is not None else (ph_type(shape) or "body")
                        fit = _fit_text(shape, tuple(int(x) for x in new), fit_role, self.plan.get("minimum_font_sizes", {})) if shape_text(shape) else {"estimated": False}
                        if fit.get("overflow_risk"):
                            self.warnings.append("slide %d unmapped shape %s has estimated text overflow" % (number, shape_name_id(shape)[1]))
                        actual = geometry(shape)
                        if actual and _overlap_area(actual, cell) != actual[2] * actual[3]:
                            raise ValueError("slide %d independent shape placement escaped its target cell" % number)
                        geometry_records.append({"source_shape_id": shape_name_id(shape)[1], "old": list(old), "new": [int(x) for x in new],
                                                 "target_cell": list(cell), "uniform_scale": scale, "kind": local(shape.tag), "text_fit": fit,
                                                 "placement": "independent contain/reflow in target cell; no source-group transform",
                                                 "format_source": "ordinary shape fallback; text font/color normalized to target theme"})
                    cursor_y += row_h + gap_y
            # Clone only target auxiliary placeholders, never layout prompt/title/body text.
            existing_aux = {ph_type(x) for x in shapes}
            next_shape_id = max([1] + [int(shape_name_id(x)[1]) for x in shapes if shape_name_id(x)[1].isdigit()]) + 1
            added_aux = []
            sp_tree = source_root.find("p:cSld/p:spTree", NS)
            clone_aux = set(self.plan.get("clone_auxiliary_types", ["ftr", "sldNum"]))
            for ph in target_phs:
                if ph["type"] not in AUX_TYPES or ph["type"] not in clone_aux or ph["type"] in existing_aux:
                    continue
                cloned = copy.deepcopy(ph["element"])
                cnv = cloned.find(".//p:cNvPr", NS)
                if cnv is not None:
                    cnv.set("id", str(next_shape_id)); cnv.set("name", "Target %s %d" % (ph["type"], next_shape_id))
                next_shape_id += 1
                sp_tree.append(cloned); added_aux.append(ph["type"])
            self.target[target_slide] = xml_bytes(source_root)
            # Presentation slide list uses fresh ids and relationships; order/hidden state remain source-driven.
            rid = _next_rid(relroot)
            relroot.append(_new_rel(rid, SLIDE_REL, relative_target("ppt/presentation.xml", target_slide)))
            sldid = ET.SubElement(pres.find("p:sldIdLst", NS), qn(P, "sldId"), {"id": str(next_id), qn(R, "id"): rid})
            if number <= len(source_slide_ids):
                old_id = source_slide_ids[number - 1].get("id")
                if old_id and old_id.isdigit(): source_id_map[int(old_id)] = next_id
            next_id += 1
            old_notes = related_part(self.source, source_slide, R + "/notesSlide")
            new_notes = related_part(self.target, target_slide, R + "/notesSlide")
            output_inspect = inspect_slide(self.target, target_slide)
            geometry_issues = []
            visible = [s for s in output_inspect["shapes"] if s["placeholder_type"] not in AUX_TYPES and
                       (s["text"] or s["kind"] in {"pic", "graphicFrame", "grpSp"}) and s.get("geometry")]
            for shape in visible:
                x, y, w, h = shape["geometry"]
                if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > tw or y + h > th:
                    geometry_issues.append("shape %s outside slide or non-positive" % shape["shape_id"])
            for i, left in enumerate(visible):
                for right in visible[i + 1:]:
                    area = _overlap_area(left["geometry"], right["geometry"])
                    smaller = min(left["geometry"][2] * left["geometry"][3], right["geometry"][2] * right["geometry"][3])
                    if smaller > 0 and area / smaller > 0.10:
                        geometry_issues.append("shapes %s/%s overlap %.1f%%" % (left["shape_id"], right["shape_id"], 100 * area / smaller))
            if geometry_issues:
                self.warnings.extend("slide %d post-layout geometry: %s" % (number, x) for x in geometry_issues)
            page_records.append({"slide_number": number, "source_slide": source_slide, "output_slide": target_slide,
                                 "source_layout": source_layout, "target_layout": target_layout, "target_layout_name": self._target_layout_name(target_layout),
                                 "target_master": target_master, "target_theme": target_theme, "layout_selection": layout_reason,
                                 "layout_geometry_check": getattr(self, "layout_diagnostics", {}).get(str(number), {}),
                                 "post_layout_geometry_issues": geometry_issues,
                                 "hidden": source_inspect["hidden"], "placeholder_mappings": [{**m, "target_placeholder": {k: v for k, v in m["target_placeholder"].items() if k != "element"}} for m in mappings],
                                 "ordinary_shape_fallbacks": geometry_records, "background_override_removed": background_removed,
                                 "text_format_cleanup": clean_counts, "auxiliary_placeholders_added": added_aux,
                                 "auxiliary_placeholders_omitted": sorted({p["type"] for p in target_phs if p["type"] in AUX_TYPES and p["type"] not in clone_aux and p["type"] not in existing_aux}),
                                 "auxiliary_omission_reason": "target cached date/header fields are not instantiated unless requested; target layout inheritance is unchanged",
                                 "source_notes": old_notes, "output_notes": new_notes,
                                 "source_shape_count": len(source_inspect["shapes"]), "output_shape_count": len(output_inspect["shapes"]),
                                 "source_text": "\n".join(s["text"] for s in source_inspect["shapes"] if s["text"] and s["placeholder_type"] not in AUX_TYPES),
                                 "output_text": "\n".join(s["text"] for s in output_inspect["shapes"] if s["text"] and s["placeholder_type"] not in AUX_TYPES),
                                 "source_formula_count": source_inspect["formula_count"], "output_formula_count": output_inspect["formula_count"],
                                 "source_has_timing": source_inspect["has_timing"], "output_has_timing": output_inspect["has_timing"],
                                 "time_seconds_estimate": None, "time_allocation_validated": False})
        if any(x["output_notes"] for x in page_records) and related_part(self.target, "ppt/presentation.xml", NOTES_MASTER_REL) is None:
            # A template without a notes master may still receive source notes. Preserve that
            # source notes master/theme as non-slide parts and register it in presentation.xml.
            source_notes_master = related_part(self.source, "ppt/presentation.xml", NOTES_MASTER_REL)
            if source_notes_master:
                copied_notes_master = self.mapping.get(source_notes_master) or self._copy_part(source_notes_master)
                notes_rid = _next_rid(relroot)
                relroot.append(_new_rel(notes_rid, NOTES_MASTER_REL, relative_target("ppt/presentation.xml", copied_notes_master)))
                notes_lst = ET.Element(qn(P, "notesMasterIdLst"))
                ET.SubElement(notes_lst, qn(P, "notesMasterId"), {qn(R, "id"): notes_rid})
                pres.insert(list(pres).index(pres.find("p:sldIdLst", NS)), notes_lst)
                self.target_notes_master = copied_notes_master
                self.changes.append({"operation": "register_source_notes_master", "part": copied_notes_master,
                                     "reason": "notes content preservation; scientific slides still inherit only target masters/themes"})
        self.target["ppt/presentation.xml"] = xml_bytes(pres)
        self.target[rels_name("ppt/presentation.xml")] = xml_bytes(relroot)
        self._copy_sections(source_id_map)
        # _copy_sections reparsed the saved presentation; persist any section additions.
        # Update application metadata where present without treating it as scientific content.
        if "docProps/app.xml" in self.target:
            app = parse(self.target["docProps/app.xml"])
            for node in app.iter():
                if local(node.tag) == "Slides": node.text = str(len(self.source_slides))
                if local(node.tag) == "Notes": node.text = str(sum(bool(r["output_notes"]) for r in page_records))
            self.target["docProps/app.xml"] = xml_bytes(app)
        self.target["[Content_Types].xml"] = content_types_bytes(self.target_ct)
        self._prune_unreachable()
        save_package(output_path, self.target)
        dependencies = self._dependency_reconciliation()
        final = inventory(output_path)
        # Timing is allocated and independently read back by validate_time_plan in
        # ppt_adapt.py; this OOXML layer never silently substitutes uniform timing.
        return AdaptResult(page_records, self.changes, self.warnings, dependencies, final)

    def _prune_unreachable(self) -> None:
        reachable: set[str] = set()
        pending = []
        for rel in internal_relationships(self.target, ""):
            if rel.get("TargetMode") != "External":
                pending.append(resolve_target("", rel.get("Target", "")))
        # rels_name('') is nonstandard; explicitly use the package root relationships.
        pending = []
        if "_rels/.rels" in self.target:
            for rel in parse(self.target["_rels/.rels"]):
                if local(rel.tag) == "Relationship" and rel.get("TargetMode") != "External":
                    pending.append(resolve_target("", rel.get("Target", "")))
        while pending:
            part = pending.pop()
            if part in reachable or part not in self.target: continue
            reachable.add(part)
            for rel in internal_relationships(self.target, part):
                if rel.get("TargetMode") != "External":
                    pending.append(resolve_target(part, rel.get("Target", "")))
        # Core package parts are not graph nodes but must be retained.
        keep = {"[Content_Types].xml", "_rels/.rels"}
        keep.update(reachable)
        keep.update(rels_name(x) for x in reachable if rels_name(x) in self.target)
        removed = [x for x in self.target if x not in keep]
        for name in removed:
            self.target.pop(name, None)
        for node in list(self.target_ct):
            if local(node.tag) == "Override" and node.get("PartName", "").lstrip("/") in removed:
                self.target_ct.remove(node)
        self.target["[Content_Types].xml"] = content_types_bytes(self.target_ct)
        self.changes.append({"operation": "prune_unreachable_parts", "count": len(removed),
                             "removed_parts": removed, "reason": "template sample slides and their unreachable dependencies are not final content"})

    def _dependency_reconciliation(self) -> list[dict[str, Any]]:
        records = []
        for target_part, origin in sorted(self.part_origin.items()):
            if target_part not in self.target:
                records.append({"source_part": origin, "output_part": target_part, "status": "lost"}); continue
            category = "slide" if re.fullmatch(r"ppt/slides/slide\d+\.xml", origin) else "dependency"
            expected = "semantic_rewrite" if category == "slide" else "byte_preserve"
            same = sha256(self.source[origin]) == sha256(self.target[target_part])
            status = "rewritten" if category == "slide" else ("preserved" if same else "changed")
            records.append({"source_part": origin, "output_part": target_part, "category": category,
                            "expected_action": expected, "source_sha256": sha256(self.source[origin]),
                            "output_sha256": sha256(self.target[target_part]), "status": status})
            if category != "slide" and not same:
                self.warnings.append("dependency changed without authorization: %s -> %s" % (origin, target_part))
        # Relationship parts require semantic rather than byte preservation: relative targets
        # may be renamed, while relationship identity/type and dependency reachability must remain.
        for target_part, origin in sorted(self.part_origin.items()):
            source_rels_name, output_rels_name = rels_name(origin), rels_name(target_part)
            if source_rels_name not in self.source and output_rels_name not in self.target:
                continue
            source_rel_root = parse(self.source[source_rels_name]) if source_rels_name in self.source else ET.Element(qn(REL, "Relationships"))
            output_rel_root = parse(self.target[output_rels_name]) if output_rels_name in self.target else ET.Element(qn(REL, "Relationships"))
            src_rels = [x for x in source_rel_root if local(x.tag) == "Relationship"]
            out_rels = [x for x in output_rel_root if local(x.tag) == "Relationship"]
            out_by_id = {x.get("Id"): x for x in out_rels}
            semantic_errors = []
            relation_records = []
            for src_rel in src_rels:
                rid, typ = src_rel.get("Id"), src_rel.get("Type")
                out_rel = out_by_id.get(rid)
                if out_rel is None or out_rel.get("Type") != typ:
                    semantic_errors.append("missing or retyped relationship " + str(rid)); continue
                external = src_rel.get("TargetMode") == "External"
                source_target = src_rel.get("Target", "") if external else resolve_target(origin, src_rel.get("Target", ""))
                output_target = out_rel.get("Target", "") if external else resolve_target(target_part, out_rel.get("Target", ""))
                if external:
                    if source_target != output_target or out_rel.get("TargetMode") != "External": semantic_errors.append("external target changed " + str(rid))
                else:
                    if output_target not in self.target: semantic_errors.append("unreachable target " + output_target)
                    if typ not in {LAYOUT_REL, NOTES_MASTER_REL}:
                        expected_target = self.mapping.get(source_target)
                        if expected_target and output_target != expected_target: semantic_errors.append("unexpected target for " + str(rid))
                relation_records.append({"id": rid, "type": typ, "source_target": source_target, "output_target": output_target,
                                         "template_replacement": typ in {LAYOUT_REL, NOTES_MASTER_REL}})
            if len(src_rels) != len(out_rels): semantic_errors.append("relationship count changed")
            status = "semantic_mismatch" if semantic_errors else "rewritten_targets_preserved"
            records.append({"source_part": source_rels_name, "output_part": output_rels_name, "category": "relationships",
                            "expected_action": "semantic_rewrite", "source_sha256": sha256(self.source.get(source_rels_name, b"")),
                            "output_sha256": sha256(self.target.get(output_rels_name, b"")), "status": status,
                            "relationships": relation_records, "semantic_errors": semantic_errors})
            if semantic_errors: self.warnings.append("relationship reconciliation failed for %s: %s" % (origin, "; ".join(semantic_errors)))
        return records


def audit_structure(pptx_path: str | Path, source_path: str | Path, template_path: str | Path,
                    page_records: list[dict[str, Any]], dependencies: list[dict[str, Any]],
                    expected_count: int | None = None) -> dict[str, Any]:
    final, source, target = inventory(pptx_path), inventory(source_path), inventory(template_path)
    source_files, final_files = load_package(source_path), load_package(pptx_path)
    target_layouts = {x["part"] for x in target["layouts"]}
    target_masters, target_themes = set(target["masters"]), {x["part"] for x in target["themes"]}
    target_hashes = {x["part"]: x["sha256"] for x in target["parts"]}
    final_hashes = {x["part"]: x["sha256"] for x in final["parts"]}
    errors, warnings = [], []
    layout_reports: dict[str, dict[str, Any]] = {}
    if expected_count is not None and final["slide_count"] != expected_count:
        errors.append("final slide count %d != required %d" % (final["slide_count"], expected_count))
    if final["slide_count"] != source["slide_count"]: errors.append("final/source slide count mismatch")
    for i, slide in enumerate(final["slides"]):
        label = "slide %d" % (i + 1)
        for role, part, allowed in (("layout", slide["layout"], target_layouts), ("master", slide["master"], target_masters), ("theme", slide["theme"], target_themes)):
            if part not in allowed: errors.append(label + " does not use a target " + role)
            elif final_hashes.get(part) != target_hashes.get(part): errors.append(label + " target " + role + " bytes differ from the supplied template")
        used_layout = slide.get("layout")
        if used_layout in final_files:
            if used_layout not in layout_reports:
                layout_reports[used_layout] = layout_geometry_report(final_files, used_layout, final["slide_size"])
            if not layout_reports[used_layout]["feasible"]:
                errors.append(label + " uses geometrically infeasible layout " + used_layout)
        if i >= len(source["slides"]): continue
        src_record = source["slides"][i]
        expected_text = "\n".join(s["text"] for s in src_record["shapes"] if s["text"] and s["placeholder_type"] not in AUX_TYPES)
        current_text = "\n".join(s["text"] for s in slide["shapes"] if s["text"] and s["placeholder_type"] not in AUX_TYPES)
        if expected_text != current_text: errors.append(label + " source/current output text differs")
        if src_record["formula_count"] != slide["formula_count"]: errors.append(label + " formula count changed")
        if src_record["has_timing"] != slide["has_timing"]: errors.append(label + " animation timing tree changed")
        if src_record["hidden"] != slide["hidden"]: errors.append(label + " hidden state changed")
        if len(src_record["shapes"]) > 1 and len(slide["shapes"]) == 1 and slide["shapes"][0]["kind"] == "pic":
            errors.append(label + " appears to be a full-page raster replacement")
        if i < len(page_records):
            layout_check = page_records[i].get("layout_geometry_check")
            if not isinstance(layout_check, dict):
                errors.append(label + " lacks layout geometry feasibility record")
            elif not layout_check.get("feasible", False):
                errors.append(label + " selected layout failed placeholder geometry feasibility")
            for issue in page_records[i].get("post_layout_geometry_issues", []):
                warnings.append(label + " post-layout geometry: " + issue)
            for mapping in page_records[i].get("placeholder_mappings", []) + page_records[i].get("ordinary_shape_fallbacks", []):
                fit = mapping.get("text_fit", {})
                if fit.get("overflow_risk"): errors.append(label + " has unresolved estimated text overflow")
                if fit.get("estimated") and fit.get("effective_size_pt_estimate", 0) + 0.01 < fit.get("minimum_size_pt", 0):
                    errors.append(label + " has text below its case minimum")
        # Re-read inherited as well as direct geometry; a mapped placeholder without
        # a direct xfrm must not evade slide-bound checks.
        visible = [s for s in slide["shapes"] if s["placeholder_type"] not in AUX_TYPES and
                   (s["text"] or s["kind"] in {"pic", "graphicFrame", "grpSp"}) and s.get("geometry")]
        for shape in visible:
            x, y, w, h = shape["geometry"]
            if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > final["slide_size"][0] or y + h > final["slide_size"][1]:
                warnings.append(label + " inherited/direct shape %s extends outside slide bounds" % shape["shape_id"])
        for j, left in enumerate(visible):
            for right in visible[j + 1:]:
                area = _overlap_area(left["geometry"], right["geometry"])
                smaller = min(left["geometry"][2] * left["geometry"][3], right["geometry"][2] * right["geometry"][3])
                if smaller > 0 and area / smaller > 0.10:
                    warnings.append(label + " shapes %s/%s overlap after layout adaptation" % (left["shape_id"], right["shape_id"]))
    # Reconcile the current package, not only the earlier adaptation-time claim.
    for dep in dependencies:
        if dep["status"] in {"lost", "changed", "semantic_mismatch"}: errors.append("dependency reconciliation failed: " + dep["source_part"])
        output_part = dep.get("output_part")
        if output_part not in final_files: errors.append("current package lost dependency " + str(output_part))
        elif sha256(final_files[output_part]) != dep.get("output_sha256"): errors.append("current dependency hash changed: " + str(output_part))
    # Picture aspect ratio/crop, direct source text overrides and geometry are checked per page.
    for i, (src, dst) in enumerate(zip(slide_paths(source_files), slide_paths(final_files)), 1):
        sr, dr = parse(source_files[src]), parse(final_files[dst])
        src_pics, dst_pics = sr.findall("p:cSld/p:spTree/p:pic", NS), dr.findall("p:cSld/p:spTree/p:pic", NS)
        if len(src_pics) != len(dst_pics):
            errors.append("slide %d picture count changed" % i); continue
        for j, (a, b) in enumerate(zip(src_pics, dst_pics), 1):
            ga, gb = geometry(a), geometry(b)
            if ga and gb and ga[2] and ga[3] and gb[2] and gb[3]:
                ratio_error = abs((ga[2] / ga[3]) - (gb[2] / gb[3])) / (ga[2] / ga[3])
                if ratio_error > 0.001: errors.append("slide %d picture %d aspect ratio changed" % (i, j))
            ca, cb = a.find("p:blipFill/a:srcRect", NS), b.find("p:blipFill/a:srcRect", NS)
            if (_element_fingerprint(ca) if ca is not None else None) != (_element_fingerprint(cb) if cb is not None else None):
                errors.append("slide %d picture %d crop changed" % (i, j))
        for shape in dr.findall("p:cSld/p:spTree/*", NS):
            if ph_type(shape) in AUX_TYPES: continue
            name, sid = shape_name_id(shape)
            geo = geometry(shape)
            if geo:
                x, y, w, h = geo
                if x < -1000 or y < -1000 or x + w > final["slide_size"][0] + 1000 or y + h > final["slide_size"][1] + 1000:
                    warnings.append("slide %d shape %s extends outside slide bounds" % (i, sid))
            for tag in ("rPr", "defRPr", "endParaRPr"):
                for prop in shape.findall(".//a:" + tag, NS):
                    if prop.get("sz") and prop.get("sz").isdigit() and int(prop.get("sz")) < 1000 and shape_text(shape):
                        errors.append("slide %d shape %s contains text below 10 pt" % (i, sid))
                    for child in prop:
                        if local(child.tag) in {"latin", "ea", "cs", "sym"}:
                            errors.append("slide %d shape %s retains direct text font %s" % (i, sid, local(child.tag)))
                        if local(child.tag) in {"solidFill", "gradFill", "pattFill"} and child.find(".//a:srgbClr", NS) is not None:
                            errors.append("slide %d shape %s retains direct absolute text color" % (i, sid))
    sp, fp = parse(source_files["ppt/presentation.xml"]), parse(final_files["ppt/presentation.xml"])
    if len(sp.findall(".//p14:section", NS)) != len(fp.findall(".//p14:section", NS)):
        errors.append("section count changed")
    for rels_part in [x for x in final_files if x.endswith(".rels")]:
        source_part = part_from_rels(rels_part)
        for rel in internal_relationships(final_files, source_part):
            if rel.get("TargetMode") != "External":
                target_part = resolve_target(source_part, rel.get("Target", ""))
                if target_part not in final_files: errors.append("unresolved current relationship: %s -> %s" % (rels_part, target_part))
    for part in final["parts"]:
        if not part.get("content_type"): errors.append("missing content type for " + part["part"])
    return {"pptx": str(pptx_path), "pptx_sha256": file_sha256(pptx_path),
            "source_sha256": source["sha256"], "template_sha256": target["sha256"],
            "final_slide_count": final["slide_count"], "errors": sorted(set(errors)), "warnings": sorted(set(warnings)),
            "structural_pass": not errors, "slides": final["slides"]}
