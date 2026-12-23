#!/usr/bin/env python3
"""Deterministic intake, hybrid SVG/PNG rendering, and scientific invariant checks.

This program does not call an image model and never labels rendering as generation.
The agent must call the actually available image tool, then use `record` with the
real output. All paths in runtime JSON are paths in that runtime, not Skill paths.
"""
from __future__ import annotations

import argparse
import base64
import copy
import datetime as dt
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)


def fail(message: str) -> None:
    raise ValueError(message)


def load_json(path: str | Path):
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: str | Path, value) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def unique(values, label: str) -> None:
    if len(values) != len(set(values)):
        fail(f"duplicate {label}")


def require_keys(obj, keys, label: str) -> None:
    if not isinstance(obj, dict):
        fail(f"{label} must be an object")
    missing = [key for key in keys if key not in obj]
    if missing:
        fail(f"{label} missing: {', '.join(missing)}")


def resolve_file(value: str, bases: list[Path]) -> Path:
    candidate = Path(value)
    choices = [candidate] if candidate.is_absolute() else [base / candidate for base in bases]
    for choice in choices:
        if choice.is_file():
            return choice.resolve()
    fail(f"file not found: {value}")


def safe_output(root: Path, relative: str) -> Path:
    if not relative or Path(relative).is_absolute():
        fail(f"output path must be relative: {relative!r}")
    root = root.resolve()
    target = (root / relative).resolve()
    if target != root and root not in target.parents:
        fail(f"output path escapes output directory: {relative}")
    return target


def png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as handle:
        header = handle.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        fail(f"not a readable PNG: {path}")
    width, height = struct.unpack(">II", header[16:24])
    if width < 1 or height < 1:
        fail(f"invalid PNG dimensions: {path}")
    return width, height


def cmd_scan(args) -> None:
    input_dir = Path(args.input_dir).resolve()
    work = Path(args.work).resolve()
    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    if not case_path.is_file() or not task_path.is_file():
        fail("input directory must contain case.json and task.md")
    case = load_json(case_path)
    files = []
    for path in sorted(input_dir.rglob("*")):
        if path.is_file() and not path.is_symlink():
            files.append({
                "path": str(path),
                "relative_path": str(path.relative_to(input_dir)),
                "size_bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            })
    contracts = []
    def visit(value, pointer=""):
        if isinstance(value, dict):
            for key, item in value.items():
                child = f"{pointer}/{key}"
                if key == "output_contract":
                    contracts.append({"pointer": child, "value": item})
                visit(item, child)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                visit(item, f"{pointer}/{index}")
    visit(case)
    snapshot = {
        "case_id": case.get("case_id"),
        "case_sha256": sha256_file(case_path),
        "task_sha256": sha256_file(task_path),
        "output_contract_occurrences": contracts,
        "note": "Inventory of inputs only; scientific meaning must be transcribed from case.json, task.md, and the actual figures.",
    }
    work.mkdir(parents=True, exist_ok=True)
    write_json(work / "input-files.json", {"input_dir": str(input_dir), "files": files})
    write_json(work / "case-snapshot.json", snapshot)
    print(json.dumps({"files": len(files), "output_contract_occurrences": len(contracts), "work": str(work)}, ensure_ascii=False))


def cmd_record(args) -> None:
    record = load_json(args.record)
    require_keys(record, ["record_id", "figure_id", "round", "operation", "tool_name", "tool_version", "status", "parameters"], "generation record")
    if record["operation"] not in {"generate", "edit"}:
        fail("generation record operation must be generate or edit; SVG composition is not image generation")
    if record["status"] not in {"success", "failed", "blocked"}:
        fail("invalid generation status")
    if not isinstance(record["round"], int) or record["round"] < 1:
        fail("round must be a positive integer")
    base = Path(args.record).resolve().parent
    if "prompt_path" in record:
        prompt = resolve_file(record["prompt_path"], [base, Path.cwd()])
        actual = sha256_file(prompt)
        if record.get("prompt_sha256") not in {None, actual}:
            fail("prompt_sha256 does not match prompt file")
        record["prompt_path"] = str(prompt)
        record["prompt_sha256"] = actual
    elif record["status"] == "success":
        fail("successful generation requires the saved exact prompt")
    if record["status"] == "success":
        output = resolve_file(record.get("output_path", ""), [base, Path.cwd()])
        actual = sha256_file(output)
        if record.get("output_sha256") not in {None, actual}:
            fail("output_sha256 does not match generated output")
        record["output_path"] = str(output)
        record["output_sha256"] = actual
    references = []
    for index, ref in enumerate(record.get("references", [])):
        if isinstance(ref, str):
            ref = {"path": ref}
        path = resolve_file(ref.get("path", ""), [base, Path.cwd()])
        actual = sha256_file(path)
        if ref.get("sha256") not in {None, actual}:
            fail(f"reference hash mismatch at index {index}")
        references.append({"path": str(path), "sha256": actual, "role": ref.get("role", "reference")})
    record["references"] = references
    record["recorded_at_utc"] = dt.datetime.now(dt.timezone.utc).isoformat()
    log = Path(args.log).resolve()
    log.parent.mkdir(parents=True, exist_ok=True)
    if log.exists():
        with log.open("r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip() and json.loads(line).get("record_id") == record["record_id"]:
                    fail(f"duplicate record_id: {record['record_id']}")
    with log.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(json.dumps({"record_id": record["record_id"], "status": record["status"], "log": str(log)}, ensure_ascii=False))


def data_uri(path: Path) -> tuple[str, str]:
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if mime not in {"image/png", "image/jpeg", "image/webp", "image/gif", "image/svg+xml"}:
        fail(f"unsupported embedded image type: {mime}")
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}", sha256_file(path)


def add_image(parent, path: Path, bounds, asset_id: str | None = None) -> None:
    href, digest = data_uri(path)
    attrs = {
        "x": str(bounds["x"]), "y": str(bounds["y"]),
        "width": str(bounds["width"]), "height": str(bounds["height"]),
        "preserveAspectRatio": bounds.get("preserveAspectRatio", "xMidYMid meet"),
        "href": href, "data-sha256": digest,
    }
    if asset_id:
        attrs["data-asset-id"] = asset_id
    ET.SubElement(parent, f"{{{SVG_NS}}}image", attrs)


def role_style(style: dict, role: str) -> dict:
    font = copy.deepcopy(style.get("font", {}))
    font.update(style.get("text_roles", {}).get(role, {}))
    font.setdefault("family", "Arial")
    font.setdefault("size", 24)
    font.setdefault("weight", "400")
    font.setdefault("color", "#111827")
    return font


def add_text(parent, label: dict, style: dict) -> None:
    font = role_style(style, label.get("role", "label"))
    attrs = {
        "id": f"label-{label['text_id']}", "data-label-id": label["text_id"],
        "data-role": label.get("role", "label"),
        "x": str(label["x"]), "y": str(label["y"]),
        "text-anchor": label.get("anchor", "middle"),
        "font-family": str(font["family"]), "font-size": str(font["size"]),
        "font-weight": str(font["weight"]), "fill": str(font["color"]),
        "xml:space": "preserve",
    }
    if label.get("associated_node_id"):
        attrs["data-associated-node"] = label["associated_node_id"]
    text = ET.SubElement(parent, f"{{{SVG_NS}}}text", attrs)
    lines = str(label["text"]).split("\n")
    for index, line in enumerate(lines):
        tspan = ET.SubElement(text, f"{{{SVG_NS}}}tspan", {
            "x": str(label["x"]),
            "dy": "0" if index == 0 else str(float(font["size"]) * 1.2),
        })
        tspan.text = line


def build_svg(spec: dict, assets: dict, style: dict, bases: list[Path]) -> ET.ElementTree:
    require_keys(spec, ["case_id", "figure_id", "style_id", "canvas", "orientation", "nodes", "edges", "labels"], "figure spec")
    if spec["case_id"] != assets.get("case_id") or spec["case_id"] != style.get("case_id"):
        fail("case_id mismatch among spec, assets, and style")
    if spec["style_id"] != style.get("style_id"):
        fail("figure uses a different or stale style_id")
    width, height = spec["canvas"].get("width"), spec["canvas"].get("height")
    if not isinstance(width, int) or not isinstance(height, int) or width < 1 or height < 1:
        fail("canvas dimensions must be positive integers")
    root = ET.Element(f"{{{SVG_NS}}}svg", {
        "width": str(width), "height": str(height), "viewBox": f"0 0 {width} {height}",
        "data-case-id": spec["case_id"], "data-figure-id": spec["figure_id"],
        "data-style-id": spec["style_id"], "data-orientation": spec["orientation"]["direction"],
    })
    title = ET.SubElement(root, f"{{{SVG_NS}}}title")
    title.text = spec.get("title", spec["figure_id"])
    defs = ET.SubElement(root, f"{{{SVG_NS}}}defs")
    line = style.get("line", {})
    marker = ET.SubElement(defs, f"{{{SVG_NS}}}marker", {
        "id": "arrow", "viewBox": "0 0 10 10", "refX": "9", "refY": "5",
        "markerWidth": str(style.get("arrow", {}).get("width", 8)),
        "markerHeight": str(style.get("arrow", {}).get("height", 8)),
        "orient": "auto-start-reverse", "markerUnits": "strokeWidth",
    })
    ET.SubElement(marker, f"{{{SVG_NS}}}path", {"d": "M 0 0 L 10 5 L 0 10 z", "fill": line.get("color", "#263746")})
    ET.SubElement(root, f"{{{SVG_NS}}}rect", {
        "id": "background", "x": "0", "y": "0", "width": str(width), "height": str(height),
        "fill": style.get("background", "#FFFFFF"),
    })
    if spec.get("base_image"):
        base = spec["base_image"]
        path = resolve_file(base["path"], bases)
        group = ET.SubElement(root, f"{{{SVG_NS}}}g", {"id": "generated-or-original-base", "data-sha256": sha256_file(path)})
        bounds = base.get("bounds", {"x": 0, "y": 0, "width": width, "height": height, "preserveAspectRatio": "none"})
        add_image(group, path, bounds)
    mask_group = ET.SubElement(root, f"{{{SVG_NS}}}g", {"id": "editable-repair-masks"})
    for index, mask in enumerate(spec.get("masks", [])):
        ET.SubElement(mask_group, f"{{{SVG_NS}}}rect", {
            "id": mask.get("mask_id", f"mask-{index}"), "x": str(mask["x"]), "y": str(mask["y"]),
            "width": str(mask["width"]), "height": str(mask["height"]),
            "rx": str(mask.get("rx", 0)), "fill": mask.get("fill", style.get("background", "#FFFFFF")),
        })
    node_group = ET.SubElement(root, f"{{{SVG_NS}}}g", {"id": "scientific-nodes"})
    node_by_id = {}
    for node in spec["nodes"]:
        require_keys(node, ["node_id", "semantic_id", "stage_id", "asset_id", "bounds"], "node")
        node_id = node["node_id"]
        if node_id in node_by_id:
            fail(f"duplicate node: {node_id}")
        node_by_id[node_id] = node
        group = ET.SubElement(node_group, f"{{{SVG_NS}}}g", {
            "id": f"node-{node_id}", "data-node-id": node_id, "data-semantic-id": node["semantic_id"],
            "data-stage-id": node["stage_id"], "data-asset-id": node["asset_id"],
        })
        bounds = node["bounds"]
        require_keys(bounds, ["x", "y", "width", "height"], f"bounds for {node_id}")
        if node.get("path"):
            path = resolve_file(node["path"], bases)
            add_image(group, path, bounds, node["asset_id"])
        elif node.get("shape"):
            shape = node["shape"]
            kind = shape.get("type", "rect")
            common = {"fill": shape.get("fill", "none"), "stroke": shape.get("stroke", line.get("color", "#263746")),
                      "stroke-width": str(shape.get("stroke_width", line.get("width", 2)))}
            if kind == "rect":
                ET.SubElement(group, f"{{{SVG_NS}}}rect", {**common, "x": str(bounds["x"]), "y": str(bounds["y"]),
                    "width": str(bounds["width"]), "height": str(bounds["height"]), "rx": str(shape.get("rx", 0))})
            elif kind in {"circle", "ellipse"}:
                attrs = {**common, "cx": str(float(bounds["x"]) + float(bounds["width"]) / 2),
                         "cy": str(float(bounds["y"]) + float(bounds["height"]) / 2)}
                if kind == "circle":
                    attrs["r"] = str(min(float(bounds["width"]), float(bounds["height"])) / 2)
                else:
                    attrs.update({"rx": str(float(bounds["width"]) / 2), "ry": str(float(bounds["height"]) / 2)})
                ET.SubElement(group, f"{{{SVG_NS}}}{kind}", attrs)
            else:
                fail(f"unsupported shape: {kind}")
        else:
            ET.SubElement(group, f"{{{SVG_NS}}}rect", {**{key: str(bounds[key]) for key in ("x", "y", "width", "height")},
                "fill": "none", "stroke": "none", "data-content": "retained-in-base-image"})
    edge_group = ET.SubElement(root, f"{{{SVG_NS}}}g", {"id": "scientific-edges"})
    for edge in spec["edges"]:
        require_keys(edge, ["edge_id", "source", "target", "directed"], "edge")
        if edge["source"] not in node_by_id or edge["target"] not in node_by_id:
            fail(f"edge {edge['edge_id']} refers to an unknown node")
        points = edge.get("points")
        if not points:
            source, target = node_by_id[edge["source"]]["bounds"], node_by_id[edge["target"]]["bounds"]
            points = [[float(source["x"]) + float(source["width"]) / 2, float(source["y"]) + float(source["height"]) / 2],
                      [float(target["x"]) + float(target["width"]) / 2, float(target["y"]) + float(target["height"]) / 2]]
        attrs = {"id": f"edge-{edge['edge_id']}", "data-edge-id": edge["edge_id"],
                 "data-source": edge["source"], "data-target": edge["target"],
                 "points": " ".join(f"{point[0]},{point[1]}" for point in points),
                 "fill": "none", "stroke": line.get("color", "#263746"),
                 "stroke-width": str(line.get("width", 2)), "stroke-linecap": "round", "stroke-linejoin": "round"}
        if edge["directed"]:
            attrs["marker-end"] = "url(#arrow)"
        if line.get("dash"):
            attrs["stroke-dasharray"] = str(line["dash"])
        ET.SubElement(edge_group, f"{{{SVG_NS}}}polyline", attrs)
    label_group = ET.SubElement(root, f"{{{SVG_NS}}}g", {"id": "editable-scientific-labels"})
    for label in spec["labels"]:
        require_keys(label, ["text_id", "text", "x", "y"], "label")
        add_text(label_group, label, style)
    return ET.ElementTree(root)


def render_png(svg_path: Path, png_path: Path, background: str) -> str:
    png_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import cairosvg  # type: ignore
        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path))
        return "cairosvg"
    except ImportError:
        pass
    if shutil.which("rsvg-convert"):
        command = ["rsvg-convert", "-o", str(png_path), str(svg_path)]
    elif shutil.which("inkscape"):
        command = ["inkscape", str(svg_path), "--export-type=png", f"--export-filename={png_path}"]
    elif shutil.which("magick"):
        command = ["magick", "-background", background, str(svg_path), str(png_path)]
    elif shutil.which("convert"):
        command = ["convert", "-background", background, str(svg_path), str(png_path)]
    else:
        fail("no SVG renderer: install cairoSVG or provide rsvg-convert, Inkscape, or ImageMagick")
    completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=120)
    if completed.returncode:
        fail(f"SVG renderer failed ({completed.returncode}): {completed.stderr[-1000:]}")
    return Path(command[0]).name


def cmd_render(args) -> None:
    spec_path = Path(args.spec).resolve()
    spec = load_json(spec_path)
    assets = load_json(args.assets)
    style = load_json(args.style)
    bases = [spec_path.parent, Path(args.assets).resolve().parent, Path(args.style).resolve().parent, Path.cwd()]
    tree = build_svg(spec, assets, style, bases)
    svg_path = Path(args.output_svg).resolve()
    png_path = Path(args.output_png).resolve()
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(svg_path, encoding="utf-8", xml_declaration=True)
    renderer = render_png(svg_path, png_path, style.get("background", "#FFFFFF"))
    size = png_size(png_path)
    expected = (spec["canvas"]["width"], spec["canvas"]["height"])
    if size != expected:
        fail(f"rendered PNG size {size} != canvas {expected}")
    write_json(args.render_record, {
        "figure_id": spec["figure_id"], "record_type": "deterministic_svg_composition_not_image_generation",
        "spec": str(spec_path), "spec_sha256": sha256_file(spec_path), "svg": str(svg_path),
        "svg_sha256": sha256_file(svg_path), "png": str(png_path), "png_sha256": sha256_file(png_path),
        "renderer": renderer, "dimensions": list(size),
    })
    print(json.dumps({"figure_id": spec["figure_id"], "svg": str(svg_path), "png": str(png_path), "renderer": renderer}, ensure_ascii=False))


def deep_subset(expected, actual, pointer="") -> list[str]:
    errors = []
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{pointer}: expected object"]
        for key, value in expected.items():
            if key not in actual:
                errors.append(f"{pointer}/{key}: missing")
            else:
                errors.extend(deep_subset(value, actual[key], f"{pointer}/{key}"))
    elif expected != actual:
        errors.append(f"{pointer}: expected {expected!r}, got {actual!r}")
    return errors


def load_generation_log(path: str | None) -> dict:
    if not path:
        return {}
    records = {}
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            rid = record.get("record_id")
            if not rid or rid in records:
                fail(f"invalid generation log at line {line_number}")
            records[rid] = record
    return records


def check_svg(svg_path: Path, figure: dict, spec: dict, style: dict, asset_by_id: dict, errors: list[str], warnings: list[str]) -> None:
    try:
        tree = ET.parse(svg_path)
    except (ET.ParseError, OSError) as exc:
        errors.append(f"{spec['figure_id']}: SVG parse failed: {exc}")
        return
    root = tree.getroot()
    for key, expected in (("data-case-id", spec["case_id"]), ("data-figure-id", spec["figure_id"]), ("data-style-id", spec["style_id"])):
        if root.attrib.get(key) != expected:
            errors.append(f"{spec['figure_id']}: SVG {key} mismatch")
    background = next((node for node in root.findall(".//{*}rect") if node.attrib.get("id") == "background"), None)
    if background is not None and background.attrib.get("fill") != style.get("background", "#FFFFFF"):
        errors.append(f"{spec['figure_id']}: SVG background differs from series background")
    marker = next((node for node in root.findall(".//{*}marker") if node.attrib.get("id") == "arrow"), None)
    if marker is not None:
        marker_path = next(iter(marker.findall("./{*}path")), None)
        if marker_path is not None and marker_path.attrib.get("fill") != style.get("line", {}).get("color", "#263746"):
            errors.append(f"{spec['figure_id']}: arrow marker fill differs from series line color")
    labels = {node.attrib.get("data-label-id"): node for node in root.findall(".//{*}text") if node.attrib.get("data-label-id")}
    expected_labels = {label["text_id"]: label for label in spec["labels"]}
    if set(labels) != set(expected_labels):
        errors.append(f"{spec['figure_id']}: editable SVG label IDs differ from spec")
    for text_id, label in expected_labels.items():
        node = labels.get(text_id)
        if node is None:
            continue
        actual_text = "".join(node.itertext())
        if actual_text != label["text"]:
            errors.append(f"{spec['figure_id']}: label {text_id} text mismatch: {actual_text!r}")
        expected_font = role_style(style, label.get("role", "label"))
        for attr, key in (("font-family", "family"), ("font-size", "size"), ("font-weight", "weight"), ("fill", "color")):
            if node.attrib.get(attr) != str(expected_font[key]):
                errors.append(f"{spec['figure_id']}: label {text_id} has non-series {attr}")
        for attr in ("x", "y"):
            if node.attrib.get(attr) != str(label[attr]):
                errors.append(f"{spec['figure_id']}: label {text_id} {attr} position changed")
        if node.attrib.get("data-associated-node") != label.get("associated_node_id"):
            errors.append(f"{spec['figure_id']}: label {text_id} SVG associated_node_id mismatch")
    edges = {node.attrib.get("data-edge-id"): node for node in root.findall(".//{*}polyline") if node.attrib.get("data-edge-id")}
    expected_edges = {edge["edge_id"]: edge for edge in spec["edges"]}
    if set(edges) != set(expected_edges):
        errors.append(f"{spec['figure_id']}: editable SVG edge IDs differ from spec")
    for edge_id, edge in expected_edges.items():
        node = edges.get(edge_id)
        if node is None:
            continue
        if node.attrib.get("data-source") != edge["source"] or node.attrib.get("data-target") != edge["target"]:
            errors.append(f"{spec['figure_id']}: edge {edge_id} direction changed")
        if edge["directed"] and "marker-end" not in node.attrib:
            errors.append(f"{spec['figure_id']}: directed edge {edge_id} lacks arrow marker")
        if node.attrib.get("stroke") != style["line"]["color"] or node.attrib.get("stroke-width") != str(style["line"]["width"]):
            errors.append(f"{spec['figure_id']}: edge {edge_id} has non-series stroke")
    nodes = {node.attrib.get("data-node-id"): node for node in root.findall(".//{*}g") if node.attrib.get("data-node-id")}
    if set(nodes) != {node["node_id"] for node in spec["nodes"]}:
        errors.append(f"{spec['figure_id']}: SVG node groups differ from spec")
    for node in spec["nodes"]:
        group = nodes.get(node["node_id"])
        if group is None or group.attrib.get("data-asset-id") != node["asset_id"]:
            errors.append(f"{spec['figure_id']}: node {node['node_id']} asset binding changed")
            continue
        if node.get("path"):
            images = group.findall(".//{*}image")
            expected_hash = asset_by_id.get(node["asset_id"], {}).get("sha256")
            if len(images) != 1:
                errors.append(f"{spec['figure_id']}: node {node['node_id']} must embed exactly one declared asset")
            elif expected_hash and images[0].attrib.get("data-sha256") != expected_hash:
                errors.append(f"{spec['figure_id']}: node {node['node_id']} embedded pixels/vector differ from declared asset hash")
        elif node.get("shape"):
            shape = node["shape"]
            kind = shape.get("type", "rect")
            if kind not in {"rect", "circle", "ellipse"}:
                errors.append(f"{spec['figure_id']}: node {node['node_id']} uses unsupported shape {kind}")
            else:
                primitives = [child for child in list(group) if child.tag == f"{{{SVG_NS}}}{kind}"]
                if len(primitives) != 1:
                    errors.append(f"{spec['figure_id']}: node {node['node_id']} must contain exactly one editable {kind}")
                else:
                    primitive = primitives[0]
                    line = style.get("line", {})
                    expected_fill = shape.get("fill", "none")
                    expected_stroke = shape.get("stroke", line.get("color", "#263746"))
                    expected_width = str(shape.get("stroke_width", line.get("width", 2)))
                    if primitive.attrib.get("fill") != expected_fill:
                        errors.append(f"{spec['figure_id']}: node {node['node_id']} shape fill differs from spec")
                    if primitive.attrib.get("stroke") != expected_stroke:
                        errors.append(f"{spec['figure_id']}: node {node['node_id']} shape stroke differs from series style")
                    if primitive.attrib.get("stroke-width") != expected_width:
                        errors.append(f"{spec['figure_id']}: node {node['node_id']} shape stroke-width differs from series style")
    if root.findall(".//{*}image"): 
        warnings.append(f"{spec['figure_id']}: SVG contains embedded raster image(s); only labels, edges, groups, and added vector shapes are editable")
    if figure.get("requires", {}).get("editable_svg"):
        if expected_labels and not labels:
            errors.append(f"{spec['figure_id']}: bitmap wrapper is not an editable SVG: required text is absent")
        if expected_edges and not edges:
            errors.append(f"{spec['figure_id']}: bitmap wrapper is not an editable SVG: required connectors are absent")


def cmd_check(args) -> None:
    inventory = load_json(args.inventory)
    assets = load_json(args.assets)
    style = load_json(args.style)
    output_dir = Path(args.output_dir).resolve()
    spec_dir = Path(args.spec_dir).resolve()
    render_record_dir = Path(args.render_record_dir).resolve() if args.render_record_dir else None
    errors: list[str] = []
    warnings: list[str] = []
    case_id = inventory.get("case_id")
    if not case_id or assets.get("case_id") != case_id or style.get("case_id") != case_id:
        errors.append("case_id missing or inconsistent across inventory/assets/style")
    for requirement, actual, label in ((inventory.get("style_requirements", {}), style, "style"),
                                       (inventory.get("asset_requirements", {}), assets, "assets")):
        errors.extend(f"{label}{item}" for item in deep_subset(requirement, actual))
    asset_records = assets.get("assets", [])
    asset_by_id = {asset.get("asset_id"): asset for asset in asset_records}
    if len(asset_by_id) != len(asset_records):
        errors.append("duplicate asset_id")
    asset_bases = [Path(args.assets).resolve().parent, Path.cwd()]
    for asset_id, asset in asset_by_id.items():
        try:
            require_keys(asset, ["asset_id", "path", "sha256", "source", "variant"], f"asset {asset_id}")
            path = resolve_file(asset["path"], asset_bases)
            if sha256_file(path) != asset["sha256"]:
                errors.append(f"asset {asset_id}: SHA-256 mismatch")
            if asset.get("delivered_path"):
                delivered = safe_output(output_dir, asset["delivered_path"])
                if not delivered.is_file():
                    errors.append(f"asset {asset_id}: delivered asset missing: {asset['delivered_path']}")
                elif sha256_file(delivered) != asset["sha256"]:
                    errors.append(f"asset {asset_id}: delivered asset SHA-256 mismatch")
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
    generation_records = load_generation_log(args.generation_log)
    for asset_id, asset in asset_by_id.items():
        for rid in asset.get("generation_record_ids", []):
            record = generation_records.get(rid)
            if not record:
                errors.append(f"asset {asset_id}: asset generation record not found: {rid}")
                continue
            if record.get("status") != "success":
                errors.append(f"asset {asset_id}: referenced generation record is not successful: {rid}")
                continue
            try:
                generated = resolve_file(record["output_path"], [Path(args.generation_log).resolve().parent])
                if sha256_file(generated) != record.get("output_sha256"):
                    errors.append(f"asset {asset_id}: generated source hash mismatch for {rid}")
            except (ValueError, OSError, KeyError) as exc:
                errors.append(f"asset {asset_id}/{rid}: {exc}")
    seen_figure_files = set()
    actual_usage = {}
    semantic_stage_assets = {}
    for figure in inventory.get("figures", []):
        fid = figure.get("figure_id", "<missing>")
        try:
            require_keys(figure, ["figure_id", "operation", "orientation", "objects", "edges", "texts", "outputs", "requires"], f"figure {fid}")
            source_file = None
            if figure.get("source_path"):
                source_file = resolve_file(figure["source_path"], [Path(args.inventory).resolve().parent, Path("/input"), Path.cwd()])
                if figure.get("source_sha256") and sha256_file(source_file) != figure["source_sha256"]:
                    errors.append(f"{fid}: original source SHA-256 changed")
            spec_path = spec_dir / f"{fid}.json"
            spec = load_json(spec_path)
            seen_figure_files.add(spec_path.resolve())
            if spec.get("case_id") != case_id or spec.get("figure_id") != fid or spec.get("style_id") != style.get("style_id"):
                errors.append(f"{fid}: case/figure/style identity mismatch")
                continue
            for rid in spec.get("asset_generation_record_ids", []):
                record = generation_records.get(rid)
                if not record:
                    errors.append(f"{fid}: shared asset generation record not found: {rid}")
                    continue
                if record.get("status") != "success":
                    errors.append(f"{fid}: shared asset generation record is not successful: {rid}")
                    continue
                try:
                    generated = resolve_file(record["output_path"], [Path(args.generation_log).resolve().parent])
                    if sha256_file(generated) != record.get("output_sha256"):
                        errors.append(f"{fid}: shared asset generated source hash mismatch for {rid}")
                except (ValueError, OSError, KeyError) as exc:
                    errors.append(f"{fid}/{rid}: {exc}")
            if spec.get("orientation") != figure["orientation"]:
                errors.append(f"{fid}: layout orientation changed")
            expected_nodes = {node["node_id"]: node for node in figure["objects"]}
            actual_nodes = {node["node_id"]: node for node in spec.get("nodes", [])}
            if len(actual_nodes) != len(spec.get("nodes", [])):
                errors.append(f"{fid}: duplicate output node IDs")
            if set(actual_nodes) != set(expected_nodes) or len(actual_nodes) != len(figure["objects"]):
                errors.append(f"{fid}: object/node omission or addition; expected {sorted(expected_nodes)}, got {sorted(actual_nodes)}")
            for node_id in set(expected_nodes) & set(actual_nodes):
                expected, actual = expected_nodes[node_id], actual_nodes[node_id]
                for key in ("semantic_id", "stage_id", "asset_id"):
                    if actual.get(key) != expected.get(key):
                        errors.append(f"{fid}/{node_id}: {key} expected {expected.get(key)!r}, got {actual.get(key)!r}")
                binding = (expected.get("semantic_id"), expected.get("stage_id"))
                previous = semantic_stage_assets.setdefault(binding, expected.get("asset_id"))
                if previous != expected.get("asset_id"):
                    errors.append(f"{fid}/{node_id}: same semantic/stage uses inconsistent assets")
                actual_usage[expected.get("asset_id")] = actual_usage.get(expected.get("asset_id"), 0) + 1
            expected_edges = {edge["edge_id"]: edge for edge in figure["edges"]}
            actual_edges = {edge["edge_id"]: edge for edge in spec.get("edges", [])}
            if set(actual_edges) != set(expected_edges):
                errors.append(f"{fid}: edge omission or addition")
            for edge_id in set(expected_edges) & set(actual_edges):
                expected, actual = expected_edges[edge_id], actual_edges[edge_id]
                for key in ("source", "target", "directed"):
                    if actual.get(key) != expected.get(key):
                        errors.append(f"{fid}/{edge_id}: {key} changed")
                if actual.get("source") in actual_nodes and actual.get("target") in actual_nodes:
                    source = actual_nodes[actual["source"]]["bounds"]
                    target = actual_nodes[actual["target"]]["bounds"]
                    sx, sy = float(source["x"]) + float(source["width"]) / 2, float(source["y"]) + float(source["height"]) / 2
                    tx, ty = float(target["x"]) + float(target["width"]) / 2, float(target["y"]) + float(target["height"]) / 2
                    direction = figure["orientation"]["direction"]
                    okay = {"left-to-right": tx > sx, "right-to-left": tx < sx,
                            "top-to-bottom": ty > sy, "bottom-to-top": ty < sy}.get(direction, True)
                    if not okay:
                        errors.append(f"{fid}/{edge_id}: geometry violates {direction}")
            expected_texts = {text["text_id"]: text for text in figure["texts"]}
            actual_texts = {text["text_id"]: text for text in spec.get("labels", [])}
            if set(actual_texts) != set(expected_texts):
                errors.append(f"{fid}: label omission or addition")
            for text_id in set(expected_texts) & set(actual_texts):
                if actual_texts[text_id].get("text") != expected_texts[text_id].get("text"):
                    errors.append(f"{fid}/{text_id}: original label/number/unit changed")
                if actual_texts[text_id].get("role", "label") != expected_texts[text_id].get("role", "label"):
                    errors.append(f"{fid}/{text_id}: text role changed")
                expected_text = expected_texts[text_id]
                actual_text = actual_texts[text_id]
                if "associated_node_id" in expected_text and actual_text.get("associated_node_id") != expected_text.get("associated_node_id"):
                    errors.append(f"{fid}/{text_id}: associated_node_id changed")
                if expected_text.get("associated_node_id") and expected_text.get("nearest_to_associated"):
                    associated = expected_text["associated_node_id"]
                    if associated not in actual_nodes:
                        errors.append(f"{fid}/{text_id}: associated node missing: {associated}")
                    else:
                        px, py = float(actual_text["x"]), float(actual_text["y"])
                        distances = {}
                        for node_id, node in actual_nodes.items():
                            box = node["bounds"]
                            cx = float(box["x"]) + float(box["width"]) / 2
                            cy = float(box["y"]) + float(box["height"]) / 2
                            distances[node_id] = (px - cx) ** 2 + (py - cy) ** 2
                        if any(node_id != associated and distance < distances[associated] for node_id, distance in distances.items()):
                            errors.append(f"{fid}/{text_id}: visual position is closer to a different node than {associated}")
            for requirement in figure.get("asset_usage", []):
                count = sum(1 for node in spec.get("nodes", []) if node.get("asset_id") == requirement["asset_id"])
                if "exact" in requirement and count != requirement["exact"]:
                    errors.append(f"{fid}: asset {requirement['asset_id']} used {count}, expected exactly {requirement['exact']}")
                if "min" in requirement and count < requirement["min"]:
                    errors.append(f"{fid}: asset {requirement['asset_id']} used {count}, minimum {requirement['min']}")
            if args.require_generation:
                ids = spec.get("generation_record_ids", [])
                if not ids:
                    errors.append(f"{fid}: no real generate/edit record linked")
                for rid in ids:
                    record = generation_records.get(rid)
                    if not record:
                        errors.append(f"{fid}: generation record not found: {rid}")
                        continue
                    if record.get("figure_id") != fid or record.get("status") != "success" or record.get("operation") not in {"generate", "edit"}:
                        errors.append(f"{fid}: invalid generation record {rid}")
                        continue
                    try:
                        output = resolve_file(record["output_path"], [Path(args.generation_log).resolve().parent])
                        if sha256_file(output) != record.get("output_sha256"):
                            errors.append(f"{fid}: generated output hash mismatch for {rid}")
                    except (ValueError, OSError, KeyError) as exc:
                        errors.append(f"{fid}/{rid}: {exc}")
            for kind, required in (("svg", figure["requires"].get("editable_svg")), ("png", figure["requires"].get("png"))):
                relative = figure["outputs"].get(kind)
                if required and not relative:
                    errors.append(f"{fid}: required {kind} output path absent")
                    continue
                if not relative:
                    continue
                path = safe_output(output_dir, relative)
                if not path.is_file():
                    if required:
                        errors.append(f"{fid}: required {kind} missing: {relative}")
                    continue
                if kind == "png":
                    try:
                        actual_size = png_size(path)
                        expected_size = (spec["canvas"]["width"], spec["canvas"]["height"])
                        if actual_size != expected_size:
                            errors.append(f"{fid}: PNG dimensions {actual_size}, expected {expected_size}")
                        if args.require_generation and source_file and source_file.suffix.lower() == ".png" and sha256_file(path) == sha256_file(source_file):
                            errors.append(f"{fid}: final PNG is byte-identical to the original; not evidence of generation or editing")
                    except ValueError as exc:
                        errors.append(str(exc))
                elif figure["requires"].get("editable_svg"):
                    check_svg(path, figure, spec, style, asset_by_id, errors, warnings)
            if render_record_dir:
                record_path = render_record_dir / f"{fid}.json"
                if not record_path.is_file():
                    errors.append(f"{fid}: render record missing: {record_path.name}")
                else:
                    record = load_json(record_path)
                    if record.get("figure_id") != fid or record.get("record_type") != "deterministic_svg_composition_not_image_generation":
                        errors.append(f"{fid}: render record identity mismatch")
                    if record.get("spec_sha256") != sha256_file(spec_path):
                        errors.append(f"{fid}: render record spec hash mismatch; re-render from the current spec")
                    for kind in ("svg", "png"):
                        relative = figure["outputs"].get(kind)
                        if not relative:
                            continue
                        path = safe_output(output_dir, relative)
                        if path.is_file() and record.get(f"{kind}_sha256") != sha256_file(path):
                            errors.append(f"{fid}: render record {kind.upper()} hash mismatch; delivered {kind.upper()} is stale or edited")
        except (ValueError, OSError, KeyError, json.JSONDecodeError) as exc:
            errors.append(f"{fid}: {exc}")
    expected_figures = {figure.get("figure_id") for figure in inventory.get("figures", [])}
    discovered = {path.stem for path in spec_dir.glob("*.json")}
    if discovered != expected_figures:
        errors.append(f"figure spec set differs from independent inventory: expected {sorted(expected_figures)}, got {sorted(discovered)}")
    for requirement in inventory.get("series_asset_usage", []):
        count = actual_usage.get(requirement["asset_id"], 0)
        if "exact" in requirement and count != requirement["exact"]:
            errors.append(f"series: asset {requirement['asset_id']} used {count}, expected exactly {requirement['exact']}")
    for filename, source in (("asset-map.json", args.assets), ("style.json", args.style)):
        target = output_dir / filename
        if not target.is_file():
            errors.append(f"missing reusable configuration artifact: {filename}")
        elif load_json(target) != load_json(source):
            errors.append(f"delivered {filename} differs from validated source")
    report = {"ok": not errors, "case_id": case_id, "errors": errors, "warnings": warnings,
              "figures_expected": len(expected_figures), "generation_records": len(generation_records),
              "render_records_checked": bool(render_record_dir),
              "note": "Passing these rules does not replace visual comparison with every original and the series contact sheet."}
    write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False))
    if errors:
        raise SystemExit(1)


def find_output_contract(case):
    found = []
    def visit(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "output_contract":
                    found.append(item)
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)
    visit(case)
    unique_contracts = []
    for item in found:
        if item not in unique_contracts:
            unique_contracts.append(item)
    if len(unique_contracts) != 1:
        fail(f"expected one distinct output_contract, found {len(unique_contracts)}")
    return unique_contracts[0]


def schema_validate(instance, schema, root_schema, pointer="$", errors=None):
    if errors is None:
        errors = []
    if schema is True or schema == {}:
        return errors
    if schema is False:
        errors.append(f"{pointer}: disallowed by false schema")
        return errors
    if not isinstance(schema, dict):
        errors.append(f"{pointer}: invalid schema")
        return errors
    if "$ref" in schema:
        ref = schema["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/"):
            errors.append(f"{pointer}: only local JSON pointers are supported")
            return errors
        target = root_schema
        try:
            for token in ref[2:].split("/"):
                token = token.replace("~1", "/").replace("~0", "~")
                target = target[int(token)] if isinstance(target, list) else target[token]
        except (KeyError, IndexError, ValueError):
            errors.append(f"{pointer}: unresolved $ref {ref}")
            return errors
        return schema_validate(instance, target, root_schema, pointer, errors)
    if "allOf" in schema:
        for sub in schema["allOf"]:
            schema_validate(instance, sub, root_schema, pointer, errors)
    if "anyOf" in schema:
        alternatives = [schema_validate(instance, sub, root_schema, pointer, []) for sub in schema["anyOf"]]
        if not any(not item for item in alternatives):
            errors.append(f"{pointer}: does not satisfy anyOf")
    if "oneOf" in schema:
        matches = sum(not schema_validate(instance, sub, root_schema, pointer, []) for sub in schema["oneOf"])
        if matches != 1:
            errors.append(f"{pointer}: satisfies {matches} oneOf branches, expected 1")
    if "const" in schema and instance != schema["const"]:
        errors.append(f"{pointer}: expected const {schema['const']!r}")
    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{pointer}: value not in enum")
    expected_type = schema.get("type")
    if expected_type:
        types = expected_type if isinstance(expected_type, list) else [expected_type]
        checks = {"object": lambda x: isinstance(x, dict), "array": lambda x: isinstance(x, list),
                  "string": lambda x: isinstance(x, str), "boolean": lambda x: isinstance(x, bool),
                  "null": lambda x: x is None, "number": lambda x: isinstance(x, (int, float)) and not isinstance(x, bool),
                  "integer": lambda x: isinstance(x, int) and not isinstance(x, bool)}
        if not any(checks.get(kind, lambda x: True)(instance) for kind in types):
            errors.append(f"{pointer}: expected type {expected_type}")
            return errors
    if isinstance(instance, dict):
        properties = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{pointer}: required property missing: {key}")
        additional = schema.get("additionalProperties", True)
        for key, value in instance.items():
            if key in properties:
                schema_validate(value, properties[key], root_schema, f"{pointer}/{key}", errors)
            elif additional is False:
                errors.append(f"{pointer}: forbidden additional property: {key}")
            elif isinstance(additional, dict):
                schema_validate(value, additional, root_schema, f"{pointer}/{key}", errors)
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{pointer}: too few items")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append(f"{pointer}: too many items")
        if schema.get("uniqueItems"):
            encoded = [json.dumps(item, sort_keys=True, ensure_ascii=False) for item in instance]
            if len(encoded) != len(set(encoded)):
                errors.append(f"{pointer}: items are not unique")
        if isinstance(schema.get("items"), dict):
            for index, item in enumerate(instance):
                schema_validate(item, schema["items"], root_schema, f"{pointer}/{index}", errors)
    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{pointer}: string too short")
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errors.append(f"{pointer}: string does not match pattern")
        if schema.get("x-output-file"):
            path = Path(instance)
            if not path.is_absolute() or not path.is_file():
                errors.append(f"{pointer}: x-output-file must be an existing absolute file path: {instance}")
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{pointer}: below minimum")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{pointer}: above maximum")
    return errors


def cmd_validate_result(args) -> None:
    case = load_json(args.case)
    result = load_json(args.result)
    expected_case_id = args.case_id or case.get("case_id")
    if not expected_case_id:
        fail("case.json has no top-level case_id; supply the exact case-specific --case-id")
    if not isinstance(result, dict) or result.get("case_id") != expected_case_id:
        fail(f"result case_id must exactly equal {expected_case_id!r}")
    contract = find_output_contract(case)
    if args.schema:
        schema = load_json(args.schema)
        schema_source = str(Path(args.schema).resolve())
    elif isinstance(contract, dict) and ("properties" in contract or "$schema" in contract or "type" in contract):
        schema = contract
        schema_source = "case.json output_contract"
    else:
        fail("output_contract is not directly a supported JSON Schema; transcribe its exact fields and closure to --schema without adding status/source fields")
    errors = schema_validate(result, schema, schema)
    report = {"ok": not errors, "case_id": expected_case_id, "schema_source": schema_source,
              "errors": errors, "result_sha256": sha256_file(args.result)}
    write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False))
    if errors:
        raise SystemExit(1)


def cmd_contact_sheet(args) -> None:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        fail("contact-sheet requires Pillow; individual PNG validation does not")
    inventory = load_json(args.inventory)
    output_dir = Path(args.output_dir).resolve()
    figures = inventory.get("figures", [])
    if not figures:
        fail("no figures")
    cell_w, cell_h, header = 800, 490, 40
    sheet = Image.new("RGB", (cell_w, cell_h * len(figures)), "white")
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 24)
    except OSError:
        font = ImageFont.load_default()
    for index, figure in enumerate(figures):
        relative = figure["outputs"].get("png")
        if not relative:
            fail(f"{figure['figure_id']}: no PNG for contact sheet")
        path = safe_output(output_dir, relative)
        image = Image.open(path).convert("RGB")
        image.thumbnail((cell_w - 20, cell_h - header - 20))
        x = (cell_w - image.width) // 2
        y = index * cell_h + header + (cell_h - header - image.height) // 2
        sheet.paste(image, (x, y))
        draw.text((12, index * cell_h + 7), figure["figure_id"], fill="#111827", font=font)
    target = Path(args.output).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(target, format="PNG")
    png_size(target)
    print(json.dumps({"contact_sheet": str(target), "figures": len(figures), "sha256": sha256_file(target)}, ensure_ascii=False))


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = root.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("scan", help="hash actual case inputs and locate output_contract")
    scan.add_argument("--input-dir", default="/input")
    scan.add_argument("--work", default="/app/work")
    scan.set_defaults(func=cmd_scan)
    record = sub.add_parser("record", help="verify and append a real image generate/edit record")
    record.add_argument("--record", required=True)
    record.add_argument("--log", required=True)
    record.set_defaults(func=cmd_record)
    render = sub.add_parser("render", help="compose editable SVG and render a real PNG; not image generation")
    render.add_argument("--spec", required=True)
    render.add_argument("--assets", required=True)
    render.add_argument("--style", required=True)
    render.add_argument("--output-svg", required=True)
    render.add_argument("--output-png", required=True)
    render.add_argument("--render-record", required=True)
    render.set_defaults(func=cmd_render)
    check = sub.add_parser("check", help="check scientific, asset, style, SVG, PNG, and generation invariants")
    check.add_argument("--inventory", required=True)
    check.add_argument("--assets", required=True)
    check.add_argument("--style", required=True)
    check.add_argument("--spec-dir", required=True)
    check.add_argument("--output-dir", default="/app/output")
    check.add_argument("--generation-log")
    check.add_argument("--require-generation", action="store_true")
    check.add_argument("--report", required=True)
    check.add_argument("--render-record-dir", help="optional directory of per-figure render records; binds current spec and delivered SVG/PNG hashes")
    check.set_defaults(func=cmd_check)
    result = sub.add_parser("validate-result", help="validate exact case_id and a case-specific output contract")
    result.add_argument("--case", default="/input/case.json")
    result.add_argument("--result", default="/app/output/result.json")
    result.add_argument("--schema", help="exact process transcription when output_contract is not JSON Schema")
    result.add_argument("--case-id")
    result.add_argument("--report", required=True)
    result.set_defaults(func=cmd_validate_result)
    sheet = sub.add_parser("contact-sheet", help="make a labeled PNG series review sheet from delivered PNGs")
    sheet.add_argument("--inventory", required=True)
    sheet.add_argument("--output-dir", default="/app/output")
    sheet.add_argument("--output", required=True)
    sheet.set_defaults(func=cmd_contact_sheet)
    return root


def main() -> None:
    args = parser().parse_args()
    try:
        args.func(args)
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
