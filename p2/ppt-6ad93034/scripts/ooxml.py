#!/usr/bin/env python3
"""Read and surgically edit PPTX OOXML without rebuilding the package.

Only parts returned in ``modified`` are changed when write_package is called.
No slide rasterization or whole-deck python-pptx save occurs on the edit path.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import posixpath
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
}
R_ID = "{%s}id" % NS["r"]
R_EMBED = "{%s}embed" % NS["r"]


class PPTXError(RuntimeError):
    pass


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_digest(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def atomic_bytes(path: str | Path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def atomic_json(path: str | Path, obj: Any) -> None:
    atomic_bytes(path, (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def parse(data: bytes) -> etree._Element:
    return etree.fromstring(data, etree.XMLParser(remove_blank_text=False, resolve_entities=False))


def serialize(root: etree._Element) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def read_package(path: str | Path) -> tuple[dict[str, bytes], list[zipfile.ZipInfo]]:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if len(names) != len(set(names)):
            raise PPTXError("Duplicate ZIP member names are unsafe; refusing to edit")
        infos = z.infolist()
        return {i.filename: z.read(i.filename) for i in infos}, infos


def resolve_part(base_part: str, target: str) -> str:
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    return posixpath.normpath(posixpath.join(posixpath.dirname(base_part), target))


def relationships(parts: dict[str, bytes], part: str) -> tuple[str, etree._Element | None, dict[str, dict[str, str]]]:
    relpath = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
    if relpath not in parts:
        return relpath, None, {}
    root = parse(parts[relpath])
    rels = {}
    for rel in root.xpath("./pr:Relationship", namespaces=NS):
        rels[rel.get("Id")] = {
            "type": rel.get("Type", ""),
            "target": rel.get("Target", ""),
            "target_mode": rel.get("TargetMode", ""),
            "part": "" if rel.get("TargetMode") == "External" else resolve_part(part, rel.get("Target", "")),
        }
    return relpath, root, rels


def paragraph_texts(element: etree._Element) -> list[str]:
    return ["".join(t.text or "" for t in p.xpath(".//a:t", namespaces=NS))
            for p in element.xpath(".//a:p", namespaces=NS)]


def element_text(element: etree._Element | None) -> str:
    return "" if element is None else "\n".join(paragraph_texts(element))


def _shape_container(cnv: etree._Element) -> etree._Element:
    node = cnv
    while node.getparent() is not None:
        node = node.getparent()
        if etree.QName(node).localname in {"sp", "pic", "graphicFrame", "cxnSp", "grpSp"}:
            return node
    raise PPTXError("Object is not inside a supported shape container")


def find_shape(slide_root: etree._Element, object_id: str | int | None = None,
               object_name: str | None = None) -> tuple[etree._Element, etree._Element]:
    if object_id is None and not object_name:
        raise PPTXError("replace_text requires object_id or object_name")
    matches = []
    for cnv in slide_root.xpath(".//p:cNvPr", namespaces=NS):
        if object_id is not None and cnv.get("id") != str(object_id):
            continue
        if object_name is not None and cnv.get("name") != object_name:
            continue
        matches.append(cnv)
    if not matches:
        raise PPTXError(f"Target object not found: id={object_id!r}, name={object_name!r}")
    if len(matches) != 1:
        raise PPTXError(f"Object locator is not unique: {len(matches)} matches")
    return _shape_container(matches[0]), matches[0]


def replace_paragraphs(container: etree._Element, new_text: str) -> None:
    """Replace text but retain the owning shape and its geometry/style.

    The first paragraph/run properties are cloned for each new paragraph. No
    fallback font, theme, master, image, chart, or page-size setting is touched.
    """
    paragraphs = container.xpath(".//a:p", namespaces=NS)
    if not paragraphs:
        raise PPTXError("Target has no DrawingML paragraphs; refusing destructive replacement")
    first = paragraphs[0]
    ppr = first.find("a:pPr", namespaces=NS)
    run = first.find("a:r", namespaces=NS)
    if run is None:
        for p in paragraphs:
            run = p.find("a:r", namespaces=NS)
            if run is not None:
                break
    rpr = None if run is None else run.find("a:rPr", namespaces=NS)
    endpr = first.find("a:endParaRPr", namespaces=NS)
    parent = first.getparent()
    # Only operate on a single text body, not nested chart/table descendants.
    direct_paras = parent.findall("a:p", namespaces=NS)
    if len(direct_paras) != len(paragraphs):
        raise PPTXError("Nested text containers require a more specific OOXML operation")
    for p in direct_paras:
        parent.remove(p)
    lines = new_text.split("\n")
    for line in lines:
        p = etree.Element("{%s}p" % NS["a"])
        if ppr is not None:
            p.append(copy.deepcopy(ppr))
        if line:
            r = etree.SubElement(p, "{%s}r" % NS["a"])
            if rpr is not None:
                r.append(copy.deepcopy(rpr))
            t = etree.SubElement(r, "{%s}t" % NS["a"])
            t.text = line
        if endpr is not None:
            p.append(copy.deepcopy(endpr))
        parent.append(p)


def notes_body(parts: dict[str, bytes], slide_part: str) -> tuple[str | None, etree._Element | None]:
    _, _, rels = relationships(parts, slide_part)
    notes = [r for r in rels.values() if r["type"].endswith("/notesSlide")]
    if not notes:
        return None, None
    if len(notes) != 1 or notes[0]["part"] not in parts:
        raise PPTXError("Slide has an invalid or ambiguous notes relationship")
    part = notes[0]["part"]
    root = parse(parts[part])
    bodies = []
    for sp in root.xpath(".//p:sp", namespaces=NS):
        ph = sp.find("./p:nvSpPr/p:nvPr/p:ph", namespaces=NS)
        if ph is not None and ph.get("type", "body") == "body":
            bodies.append(sp)
    if len(bodies) != 1:
        raise PPTXError("Notes body placeholder is missing or ambiguous")
    return part, bodies[0]


def slide_records(parts: dict[str, bytes]) -> list[dict[str, Any]]:
    pres_part = "ppt/presentation.xml"
    if pres_part not in parts:
        raise PPTXError("Not a presentation package: ppt/presentation.xml is absent")
    pres = parse(parts[pres_part])
    _, _, prels = relationships(parts, pres_part)
    records = []
    for index, sldid in enumerate(pres.xpath("./p:sldIdLst/p:sldId", namespaces=NS), 1):
        rid = sldid.get(R_ID)
        if rid not in prels or not prels[rid]["part"]:
            raise PPTXError(f"Unresolved slide relationship {rid}")
        part = prels[rid]["part"]
        root = parse(parts[part])
        csld = root.find("p:cSld", namespaces=NS)
        cname = "" if csld is None else csld.get("name", "")
        sid = cname or f"sldId-{sldid.get('id')}"
        _, _, srels = relationships(parts, part)
        layouts = [r["part"] for r in srels.values() if r["type"].endswith("/slideLayout")]
        notes = [r["part"] for r in srels.values() if r["type"].endswith("/notesSlide")]
        objects = []
        for cnv in root.xpath(".//p:cNvPr", namespaces=NS):
            try:
                shape = _shape_container(cnv)
            except PPTXError:
                continue
            kind = etree.QName(shape).localname
            graphic = shape.find(".//a:graphicData", namespaces=NS)
            uri = "" if graphic is None else graphic.get("uri", "")
            chart = shape.find(".//c:chart", namespaces=NS)
            objects.append({
                "object_id": cnv.get("id"), "object_name": cnv.get("name", ""),
                "kind": kind, "graphic_uri": uri,
                "chart_relationship": "" if chart is None else chart.get(R_ID, ""),
                "text": element_text(shape),
            })
        notes_text = ""
        if notes:
            _, body = notes_body(parts, part)
            notes_text = element_text(body)
        records.append({
            "position": index, "slide_id": sid, "cSld_name": cname,
            "presentation_sldId": sldid.get("id"), "relationship_id": rid,
            "slide_part": part, "slide_sha256": digest(parts[part]),
            "layout_part": layouts[0] if len(layouts) == 1 else None,
            "notes_part": notes[0] if len(notes) == 1 else None,
            "notes_text": notes_text, "notes_sha256": digest(parts[notes[0]]) if notes else None,
            "objects": objects,
        })
    ids = [r["slide_id"] for r in records]
    if len(ids) != len(set(ids)):
        raise PPTXError("Slide IDs are not unique; use presentation_sldId in patch targets")
    return records


def inventory(path: str | Path) -> dict[str, Any]:
    parts, _ = read_package(path)
    slides = slide_records(parts)
    groups = {
        "masters": [], "layouts": [], "themes": [], "notes": [], "charts": [],
        "embeddings": [], "diagrams": [], "media": [], "other_special": [],
    }
    for name, data in parts.items():
        if name.startswith("ppt/slideMasters/") and name.endswith(".xml"):
            groups["masters"].append(name)
        elif name.startswith("ppt/slideLayouts/") and name.endswith(".xml"):
            groups["layouts"].append(name)
        elif name.startswith("ppt/theme/"):
            groups["themes"].append(name)
        elif name.startswith("ppt/notesSlides/") and name.endswith(".xml"):
            groups["notes"].append(name)
        elif name.startswith("ppt/charts/") and name.endswith(".xml"):
            groups["charts"].append(name)
        elif name.startswith("ppt/embeddings/"):
            groups["embeddings"].append(name)
        elif name.startswith("ppt/diagrams/"):
            groups["diagrams"].append(name)
        elif name.startswith("ppt/media/"):
            groups["media"].append(name)
        elif any(x in name for x in ("/oleObject", "/activeX", "/ctrlProps", "/customXml")):
            groups["other_special"].append(name)
    return {
        "deck_path": str(path), "deck_sha256": file_digest(path), "slide_count": len(slides),
        "slides": slides,
        "part_hashes": {n: digest(d) for n, d in sorted(parts.items())},
        "special_parts": {k: {n: digest(parts[n]) for n in sorted(v)} for k, v in groups.items()},
    }


def _locate_slide(slides: list[dict[str, Any]], slide_id: str) -> dict[str, Any]:
    matches = [s for s in slides if slide_id in {s["slide_id"], f"sldId-{s['presentation_sldId']}"}]
    if not matches:
        raise PPTXError(f"Target slide does not exist: {slide_id}")
    if len(matches) != 1:
        raise PPTXError(f"Target slide is ambiguous: {slide_id}")
    return matches[0]


def _chart_part(parts: dict[str, bytes], slide_part: str, shape: etree._Element) -> str:
    chart = shape.find(".//c:chart", namespaces=NS)
    if chart is None:
        raise PPTXError("Target object is not a native chart")
    _, _, rels = relationships(parts, slide_part)
    rid = chart.get(R_ID)
    if rid not in rels:
        raise PPTXError("Chart relationship is unresolved")
    part = rels[rid]["part"]
    if part not in parts or not part.startswith("ppt/charts/"):
        raise PPTXError("Chart target is not a native chart part")
    return part


def apply_operations(parts: dict[str, bytes], patch: dict[str, Any]) -> tuple[dict[str, bytes], list[dict[str, Any]]]:
    """Apply an allow-listed patch in memory; abort atomically on any error."""
    slides = slide_records(parts)
    operations = patch.get("operations")
    if not isinstance(operations, list) or not operations:
        raise PPTXError("Patch must contain a non-empty operations list")
    declared = patch.get("target_slide_ids")
    if not isinstance(declared, list) or not declared:
        raise PPTXError("Patch must explicitly declare target_slide_ids")
    declared_resolved = {_locate_slide(slides, x)["slide_part"] for x in declared}
    effects = patch.get("effects", {})
    authorization = patch.get("authorization", {})
    for effect in ("audience_change", "language_change", "reorder", "slide_count_change"):
        if effects.get(effect) and not authorization.get(effect):
            raise PPTXError(f"Unauthorized {effect}; refusing patch")
    if effects.get("slide_count_change"):
        raise PPTXError("This surgical editor never adds/deletes slides; regenerate only when explicitly requested")
    if patch.get("new_facts"):
        raise PPTXError("Patch declares new facts; surgical edit requires source-bound semantic anchors instead")

    modified: dict[str, bytes] = {}
    records = []
    touched_slides = set()
    for op in operations:
        kind = op.get("op")
        if kind == "move_slide":
            if not authorization.get("reorder"):
                raise PPTXError("move_slide requires explicit reorder authorization")
            continue
        sid = op.get("slide_id")
        slide = _locate_slide(slides, sid)
        part = slide["slide_part"]
        if part not in declared_resolved:
            raise PPTXError(f"Operation targets undeclared slide: {sid}")
        touched_slides.add(part)
        expected = patch.get("expected_slide_hashes", {}).get(sid)
        if expected and expected != slide["slide_sha256"]:
            raise PPTXError(f"Precondition hash mismatch for {sid}")
        if kind == "replace_text":
            root = parse(modified.get(part, parts[part]))
            shape, cnv = find_shape(root, op.get("object_id"), op.get("object_name"))
            tx = shape.find("p:txBody", namespaces=NS)
            if tx is None:
                raise PPTXError("replace_text target is not a text shape; chart/table types are preserved")
            before = element_text(tx)
            if before != op.get("old_text"):
                raise PPTXError(f"Original text mismatch for {sid}/{cnv.get('name')}: refusing similar-object edit")
            replace_paragraphs(tx, op["new_text"])
            modified[part] = serialize(root)
            after = op["new_text"]
            records.append({"op": kind, "slide_id": sid, "slide_part": part,
                            "object_id": cnv.get("id"), "object_name": cnv.get("name"),
                            "before": before, "after": after, "changed_part": part,
                            "evidence": op.get("evidence", [])})
        elif kind == "replace_notes":
            notes_part, body = notes_body(parts, part)
            if notes_part is None:
                raise PPTXError("Starting slide has no notes part; add notes through a template-aware notes operation")
            # Reparse a possibly already modified notes part, then locate its body again.
            tmp_parts = dict(parts)
            tmp_parts.update(modified)
            notes_part, body = notes_body(tmp_parts, part)
            before = element_text(body)
            if before != op.get("old_text"):
                raise PPTXError(f"Original notes mismatch for {sid}")
            replace_paragraphs(body, op["new_text"])
            modified[notes_part] = serialize(body.getroottree().getroot())
            records.append({"op": kind, "slide_id": sid, "slide_part": part,
                            "before": before, "after": op["new_text"], "changed_part": notes_part,
                            "evidence": op.get("evidence", [])})
        elif kind == "replace_chart_title":
            slide_root = parse(modified.get(part, parts[part]))
            shape, cnv = find_shape(slide_root, op.get("object_id"), op.get("object_name"))
            chart_part = _chart_part(parts, part, shape)
            chart_root = parse(modified.get(chart_part, parts[chart_part]))
            titles = chart_root.xpath("./c:chart/c:title", namespaces=NS)
            if len(titles) != 1:
                raise PPTXError("Native chart title is missing or ambiguous")
            before = element_text(titles[0])
            if before != op.get("old_text"):
                raise PPTXError("Original chart title mismatch")
            rich = titles[0].find("c:tx/c:rich", namespaces=NS)
            if rich is None:
                raise PPTXError("Only existing rich-text chart titles can be replaced surgically")
            replace_paragraphs(rich, op["new_text"])
            modified[chart_part] = serialize(chart_root)
            records.append({"op": kind, "slide_id": sid, "slide_part": part,
                            "object_id": cnv.get("id"), "object_name": cnv.get("name"),
                            "before": before, "after": op["new_text"], "changed_part": chart_part,
                            "chart_type_preserved": True, "evidence": op.get("evidence", [])})
        else:
            raise PPTXError(f"Unsupported surgical operation: {kind}")

    if any(o.get("op") == "move_slide" for o in operations):
        pres_part = "ppt/presentation.xml"
        root = parse(modified.get(pres_part, parts[pres_part]))
        lst = root.find("p:sldIdLst", namespaces=NS)
        by_id = {x.get("id"): x for x in lst.findall("p:sldId", namespaces=NS)}
        for op in [o for o in operations if o.get("op") == "move_slide"]:
            slide = _locate_slide(slides, op["slide_id"])
            node = by_id[slide["presentation_sldId"]]
            lst.remove(node)
            position = int(op["new_position"])
            if position < 1 or position > len(lst) + 1:
                raise PPTXError("new_position is outside the deck")
            lst.insert(position - 1, node)
            records.append({"op": "move_slide", "slide_id": op["slide_id"],
                            "before": slide["position"], "after": position,
                            "changed_part": pres_part, "evidence": op.get("evidence", [])})
        modified[pres_part] = serialize(root)

    actual_slide_changes = {s["slide_part"] for s in slide_records({**parts, **modified})
                            if digest(modified.get(s["slide_part"], parts[s["slide_part"]])) != s["slide_sha256"]}
    if not actual_slide_changes.issubset(declared_resolved):
        raise PPTXError("A non-target slide would change; patch aborted")
    protected_prefixes = ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/", "ppt/notesMasters/")
    for name in modified:
        if name.startswith(protected_prefixes):
            raise PPTXError(f"Global master/layout/theme modification is not allowed on edit path: {name}")
    # Charts, SmartArt, OLE and workbooks on non-target slides must remain byte-identical.
    target_related = set(declared_resolved)
    for s in slides:
        if s["slide_part"] in declared_resolved:
            _, _, rels = relationships(parts, s["slide_part"])
            target_related.update(r["part"] for r in rels.values() if r["part"])
    for name in modified:
        special = name.startswith(("ppt/charts/", "ppt/diagrams/", "ppt/embeddings/", "ppt/media/"))
        if special and name not in target_related:
            raise PPTXError(f"Special Office part outside target relationship closure would change: {name}")
    return modified, records


def write_package(base_path: str | Path, out_path: str | Path, modified: dict[str, bytes]) -> None:
    parts, infos = read_package(base_path)
    unknown = set(modified) - set(parts)
    if unknown:
        raise PPTXError(f"Surgical editor cannot introduce unregistered parts: {sorted(unknown)}")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=out_path.name + ".", dir=str(out_path.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w") as dst:
            for info in infos:
                data = modified.get(info.filename, parts[info.filename])
                # Reuse each original ZipInfo to retain member metadata and compression method.
                dst.writestr(copy.copy(info), data)
        atomic_bytes(out_path, Path(tmp).read_bytes())
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def diff_inventories(before: dict[str, Any], after: dict[str, Any],
                     target_slide_ids: list[str] | None = None) -> dict[str, Any]:
    bslides = {s["slide_part"]: s for s in before["slides"]}
    aslides = {s["slide_part"]: s for s in after["slides"]}
    target_parts = {s["slide_part"] for s in before["slides"]
                    if target_slide_ids and (s["slide_id"] in target_slide_ids or
                                             f"sldId-{s['presentation_sldId']}" in target_slide_ids)}
    pages = []
    for part in sorted(set(bslides) | set(aslides), key=lambda p: (bslides.get(p) or aslides[p])["position"]):
        b, a = bslides.get(part), aslides.get(part)
        if b is None or a is None:
            pages.append({"slide_part": part, "status": "added" if b is None else "removed"})
            continue
        bobj = {(o["object_id"], o["object_name"]): o for o in b["objects"]}
        aobj = {(o["object_id"], o["object_name"]): o for o in a["objects"]}
        objects = []
        for key in sorted(set(bobj) | set(aobj)):
            x, y = bobj.get(key), aobj.get(key)
            if x != y:
                objects.append({"object_id": key[0], "object_name": key[1],
                                "before": None if x is None else x.get("text", ""),
                                "after": None if y is None else y.get("text", ""),
                                "kind_before": None if x is None else x["kind"],
                                "kind_after": None if y is None else y["kind"]})
        changed = b["slide_sha256"] != a["slide_sha256"] or b["notes_sha256"] != a["notes_sha256"]
        unexpected = changed and bool(target_slide_ids) and part not in target_parts
        pages.append({"slide_id_before": b["slide_id"], "slide_id_after": a["slide_id"],
                      "slide_part": part, "position_before": b["position"], "position_after": a["position"],
                      "status": "modified" if changed else "unchanged", "unexpected_non_target_change": unexpected,
                      "before_slide_sha256": b["slide_sha256"], "after_slide_sha256": a["slide_sha256"],
                      "before_notes_sha256": b["notes_sha256"], "after_notes_sha256": a["notes_sha256"],
                      "layout_before": b["layout_part"], "layout_after": a["layout_part"],
                      "notes_before": b["notes_text"], "notes_after": a["notes_text"],
                      "object_changes": objects})
    bp, ap = before["part_hashes"], after["part_hashes"]
    changed_parts = [p for p in sorted(set(bp) | set(ap)) if bp.get(p) != ap.get(p)]
    special_changes = {}
    for group in before["special_parts"]:
        bg, ag = before["special_parts"][group], after["special_parts"][group]
        changed = [p for p in sorted(set(bg) | set(ag)) if bg.get(p) != ag.get(p)]
        if changed:
            special_changes[group] = changed
    return {
        "before_deck_sha256": before["deck_sha256"], "after_deck_sha256": after["deck_sha256"],
        "slide_count_before": before["slide_count"], "slide_count_after": after["slide_count"],
        "target_slide_ids": target_slide_ids or [], "pages": pages,
        "changed_parts": changed_parts, "special_part_changes": special_changes,
        "unexpected_non_target_changes": [p["slide_part"] for p in pages if p.get("unexpected_non_target_change")],
        "unchanged_non_target_verified": not any(p.get("unexpected_non_target_change") for p in pages),
    }
