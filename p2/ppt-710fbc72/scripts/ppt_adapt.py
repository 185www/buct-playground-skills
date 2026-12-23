#!/usr/bin/env python3
"""Whole-deck academic PPT template adaptation and reproducible rendering.

Runtime dependency: Python 3 standard library. Rendering uses LibreOffice and
Poppler (pdftoppm/pdfinfo/pdftotext); no high-level PPT library rewrites output.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from contract import atomic_json, case_identifier, initial_result, populate_result
from ooxml import Adapter, audit_structure, file_sha256, inventory
from readback import validate_page_evidence, validate_time_plan


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_json(path: str | Path) -> Any:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def source_descriptors(paths: list[Path], roles: dict[str, str] | None = None) -> list[dict[str, Any]]:
    roles = roles or {}
    result = []
    for path in paths:
        if path.is_file():
            result.append({"path": str(path), "sha256": file_sha256(path), "bytes": path.stat().st_size,
                           "role": roles.get(str(path), "input")})
    return result


def find_named_values(node: Any, names: set[str]) -> list[Any]:
    found = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key in names: found.append(value)
            found.extend(find_named_values(value, names))
    elif isinstance(node, list):
        for value in node: found.extend(find_named_values(value, names))
    return found


def discover_inputs(case_path: Path) -> tuple[Path, Path, list[Path]]:
    case = read_json(case_path)
    candidates = []
    for text in find_named_values(case, {"source_deck", "starting_deck", "template", "target_template", "template_path", "source_path", "files", "artifacts"}):
        values = text if isinstance(text, list) else [text]
        for value in values:
            if isinstance(value, str): candidates.append(value)
            elif isinstance(value, dict):
                candidates.extend(str(v) for k, v in value.items() if k in {"path", "file", "filename"} and isinstance(v, str))
    root_files = [x for x in case_path.parent.rglob("*") if x.is_file()]
    for path in root_files:
        if path.suffix.lower() in {".pptx", ".potx"}: candidates.append(str(path))
    unique = []
    for value in candidates:
        path = Path(value)
        if not path.is_absolute(): path = case_path.parent / path
        path = path.resolve()
        if path.exists() and path.suffix.lower() in {".pptx", ".potx"} and path not in unique: unique.append(path)
    if len(unique) < 2:
        raise ValueError("could not discover both starting deck and target template; pass --source and --template")
    templates = [x for x in unique if re.search(r"template|target|master|layout|模板|母版", x.name, re.I)]
    sources = [x for x in unique if re.search(r"source|start|deck|input|源|原稿", x.name, re.I) and x not in templates]
    template = templates[0] if len(templates) == 1 else None
    source = sources[0] if len(sources) == 1 else None
    if template is None and len(unique) == 2:
        # The non-source named file is a safer template choice than lexical order.
        template = next((x for x in unique if x not in sources), None)
    if source is None and template is not None:
        remaining = [x for x in unique if x != template]
        if len(remaining) == 1: source = remaining[0]
    if source is None or template is None or source == template:
        raise ValueError("ambiguous source/template discovery; pass both paths explicitly")
    return source, template, root_files


def default_plan(case: dict[str, Any]) -> dict[str, Any]:
    plan: dict[str, Any] = {"case": case, "minimum_font_sizes": {"title": 24, "body": 16, "table": 12},
                            "slide_layout_map": {}, "page_evidence": {}, "deviations": {},
                            "preserve_background_slides": []}
    for key in ("exact_slide_count", "exact_page_count", "slide_count", "page_count", "audience", "total_minutes", "total_time_minutes"):
        values = find_named_values(case, {key})
        if values:
            plan["total_minutes" if key == "total_time_minutes" else key] = values[0]
    supplied_sizes = find_named_values(case, {"minimum_font_sizes"})
    if supplied_sizes and isinstance(supplied_sizes[0], dict):
        plan["minimum_font_sizes"].update(supplied_sizes[0])
    for key, role in (("min_title_font_pt", "title"), ("min_body_font_pt", "body"), ("min_table_font_pt", "table")):
        values = find_named_values(case, {key})
        if values and isinstance(values[0], (int, float)): plan["minimum_font_sizes"][role] = values[0]
    plan["clone_auxiliary_types"] = ["ftr", "sldNum"]
    return plan


def default_page_evidence(source_inventory: dict[str, Any], source_path: Path) -> dict[str, list[dict[str, str]]]:
    """Create only directly readable source-slide locators; never invent paper locators."""
    evidence = {}
    for slide in source_inventory.get("slides", []):
        number = int(slide["slide_number"])
        shape_ids = [x["shape_id"] for x in slide.get("shapes", []) if x.get("shape_id") and
                     (x.get("text") or x.get("kind") in {"pic", "graphicFrame", "grpSp"})]
        locator = "ppt/slides/slide%d.xml" % number
        if shape_ids:
            locator += " shapes " + ",".join(shape_ids)
        evidence[str(number)] = [{"source": source_path.name, "locator": locator,
                                  "role": "actual source-slide object readback"}]
    return evidence


def command_record(argv: list[str], timeout: int = 180, env: dict[str, str] | None = None) -> dict[str, Any]:
    started = time.monotonic()
    try:
        run = subprocess.run(argv, text=True, capture_output=True, timeout=timeout, env=env)
        record = {"command": argv, "exit_code": run.returncode, "duration_seconds": round(time.monotonic() - started, 3),
                  "stdout": run.stdout[-4000:], "stderr": run.stderr[-4000:]}
    except subprocess.TimeoutExpired as exc:
        record = {"command": argv, "exit_code": 124, "duration_seconds": round(time.monotonic() - started, 3),
                  "stdout": (exc.stdout or "")[-4000:] if isinstance(exc.stdout, str) else "",
                  "stderr": "command timeout", "timeout": True}
    return record


def png_dimensions(path: Path) -> tuple[int, int]:
    with open(path, "rb") as handle:
        header = handle.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError("not a PNG: " + str(path))
    return struct.unpack(">II", header[16:24])


def extra_presentations(output_dir: Path) -> list[str]:
    """List presentation files other than the single contracted final.pptx."""
    expected = (output_dir / "final.pptx").resolve()
    extras = []
    if output_dir.is_dir():
        for path in sorted(output_dir.rglob("*")):
            if path.is_file() and path.suffix.lower() in {".pptx", ".potx"} and path.resolve() != expected:
                extras.append(str(path.relative_to(output_dir)))
    return extras


def render_deck(pptx: Path, output_dir: Path, work_dir: Path, engine: str = "libreoffice") -> dict[str, Any]:
    if engine != "libreoffice":
        raise ValueError("only the real libreoffice engine is supported by this script")
    office = shutil.which("libreoffice") or shutil.which("soffice")
    if not office: raise RuntimeError("LibreOffice/soffice is not available")
    pdftoppm, pdfinfo = shutil.which("pdftoppm"), shutil.which("pdfinfo")
    if not pdftoppm or not pdfinfo: raise RuntimeError("Poppler pdftoppm/pdfinfo is required")
    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    records = []
    version = command_record([office, "--version"], timeout=30)
    records.append(version)
    with tempfile.TemporaryDirectory(prefix="ppt-render-", dir=work_dir) as tmp_text:
        tmp = Path(tmp_text)
        profile = tmp / "profile"
        profile_uri = profile.resolve().as_uri()
        convert = command_record([office, "-env:UserInstallation=" + profile_uri, "--headless", "--convert-to", "pdf",
                                  "--outdir", str(tmp), str(pptx)], timeout=240)
        records.append(convert)
        generated = tmp / (pptx.stem + ".pdf")
        if convert["exit_code"] != 0 or not generated.exists():
            atomic_json(output_dir / "render-manifest.json", {"status": "failed", "commands": records, "checked_at": now()})
            raise RuntimeError("LibreOffice PDF export failed; see render-manifest.json")
        final_pdf = output_dir / "final.pdf"
        shutil.copyfile(generated, final_pdf)
        info = command_record([pdfinfo, str(final_pdf)], timeout=30); records.append(info)
        match = re.search(r"^Pages:\s+(\d+)", info["stdout"], re.M)
        if not match: raise RuntimeError("could not read exported PDF page count")
        pages = int(match.group(1))
        png_tmp = tmp / "png"; png_tmp.mkdir()
        raster = command_record([pdftoppm, "-png", "-r", "120", str(final_pdf), str(png_tmp / "page")], timeout=240)
        records.append(raster)
        if raster["exit_code"] != 0: raise RuntimeError("PDF to PNG rendering failed")
        produced = sorted(png_tmp.glob("page-*.png"), key=lambda p: int(re.search(r"(\d+)$", p.stem).group(1)))
        if len(produced) != pages: raise RuntimeError("PNG/PDF page count mismatch")
        final_png = output_dir / "png"
        if final_png.exists(): shutil.rmtree(final_png)
        final_png.mkdir()
        png_records = []
        for index, old in enumerate(produced, 1):
            new = final_png / ("slide-%02d.png" % index)
            shutil.copyfile(old, new)
            width, height = png_dimensions(new)
            png_records.append({"slide_number": index, "path": str(new), "sha256": file_sha256(new), "width": width, "height": height})
        bbox_file = output_dir / "render-text-bbox.html"
        bbox = command_record([shutil.which("pdftotext") or "pdftotext", "-bbox-layout", str(final_pdf), str(bbox_file)], timeout=60)
        records.append(bbox)
        text_file = work_dir / "rendered-text.txt"
        text = command_record([shutil.which("pdftotext") or "pdftotext", "-layout", str(final_pdf), str(text_file)], timeout=60)
        records.append(text)
        font_records = []
        pdffonts = shutil.which("pdffonts")
        if pdffonts:
            font_records.append(command_record([pdffonts, str(final_pdf)], timeout=30))
    font_availability = []
    final_inventory = inventory(pptx)
    used_themes = {x["theme"] for x in final_inventory["slides"] if x.get("theme")}
    requested_fonts = sorted({face for theme in final_inventory["themes"] if theme.get("part") in used_themes
                              for group in theme.get("fonts", {}).values() for kind, face in group.items()
                              if face and not face.startswith("+")})
    fc_match = shutil.which("fc-match")
    if fc_match:
        for face in requested_fonts:
            matched = command_record([fc_match, "-f", "%{family}\\n", face], timeout=15)
            actual = matched["stdout"].strip()
            font_availability.append({"requested": face, "matched": actual, "fallback": actual.split(",")[0].strip().lower() != face.lower(),
                                      "command": matched})
    manifest = {"status": "rendered", "engine": "LibreOffice", "engine_version": version["stdout"].strip(),
                "pptx": str(pptx), "pptx_sha256": file_sha256(pptx), "pdf": str(final_pdf), "pdf_sha256": file_sha256(final_pdf),
                "pdf_pages": pages, "png": png_records, "commands": records, "font_inspection": font_records,
                "font_availability": font_availability,
                "checked_at": now(), "fresh_export": True,
                "visual_review": "not implied by rendering; inspect every PNG against source and target"}
    atomic_json(output_dir / "render-manifest.json", manifest)
    return manifest


def pending_visual_review(pptx_path: Path) -> dict[str, Any]:
    count = inventory(pptx_path)["slide_count"]
    return {"status": "pending", "unchecked_slides": list(range(1, count + 1)),
            "slides": [{"slide_number": i, "checked": False, "source_compared": False, "target_compared": False,
                        "issues": [], "notes": "not yet visually inspected"} for i in range(1, count + 1)]}


def audit_bbox(bbox_path: Path) -> list[str]:
    if not bbox_path.exists(): return ["PDF text bounding-box report unavailable"]
    import xml.etree.ElementTree as ET
    try:
        root = ET.parse(bbox_path).getroot()
    except ET.ParseError as exc:
        return ["could not parse PDF bbox report: %s" % exc]
    warnings = []
    pages = [x for x in root.iter() if x.tag.rsplit("}", 1)[-1] == "page"]
    for number, page in enumerate(pages, 1):
        try: width, height = float(page.get("width")), float(page.get("height"))
        except (TypeError, ValueError): continue
        for word in [x for x in page.iter() if x.tag.rsplit("}", 1)[-1] == "word"]:
            try:
                box = [float(word.get(k)) for k in ("xMin", "yMin", "xMax", "yMax")]
            except (TypeError, ValueError): continue
            if box[0] < -0.5 or box[1] < -0.5 or box[2] > width + 0.5 or box[3] > height + 0.5:
                warnings.append("PDF page %d has text outside MediaBox: %r" % (number, word.text))
    return warnings


def validate_visual(review: dict[str, Any], count: int) -> tuple[list[int], list[str]]:
    slides = review.get("slides", []) if isinstance(review, dict) else []
    by_number = {x.get("slide_number"): x for x in slides if isinstance(x, dict)}
    unchecked, issues = [], []
    for number in range(1, count + 1):
        item = by_number.get(number)
        if not item or not item.get("checked") or not item.get("source_compared") or not item.get("target_compared"):
            unchecked.append(number)
        elif item.get("issues"):
            issues.extend("slide %d: %s" % (number, x) for x in item["issues"])
    return unchecked, issues


def run_pipeline(args: argparse.Namespace) -> int:
    started_monotonic = time.monotonic()
    case_path = Path(args.case).resolve()
    output, work = Path(args.output).resolve(), Path(args.work).resolve()
    output.mkdir(parents=True, exist_ok=True); work.mkdir(parents=True, exist_ok=True)
    if args.repair_round not in {0, 1}:
        raise ValueError("only the initial pass and one defect-triggered repair round are permitted")
    closure = {"started_at": now(), "repair_round": args.repair_round, "milestones": {},
               "policy": "bounded analysis; complete deck first; at most one real-defect repair; final audit only"}
    atomic_json(output / "closure.json", closure)
    case = read_json(case_path)
    # Contract discovery precedes expensive inspection. This file always lives in final output.
    result = initial_result(case, [], "run initialized; inputs and rendering not yet verified")
    result_path = output / "result.json"
    atomic_json(result_path, result)
    sources: list[dict[str, Any]] = []
    uncertainty: list[str] = ["No scientific or visual validation had completed when the initial partial result was written."]
    changes: list[dict[str, Any]] = [{"at": now(), "operation": "initialize_partial_result"}]
    artifacts: dict[str, Any] = {}
    current_pages: list[dict[str, Any]] = []
    try:
        if args.source and args.template:
            source, template = Path(args.source).resolve(), Path(args.template).resolve()
            all_inputs = [x for x in case_path.parent.rglob("*") if x.is_file()]
        else:
            source, template, all_inputs = discover_inputs(case_path)
        roles = {str(source): "starting_deck", str(template): "target_template", str(case_path): "case_contract"}
        task_path = Path(args.task).resolve() if args.task else case_path.parent / "task.md"
        if task_path.exists(): roles[str(task_path)] = "task_instructions"
        sources = source_descriptors(all_inputs, roles)
        # Read-only inputs are hashed and copied; adaptation never writes to these paths.
        input_copies = work / "input-copies"; input_copies.mkdir(exist_ok=True)
        source_copy = input_copies / ("source" + source.suffix.lower())
        template_copy = input_copies / ("target" + template.suffix.lower())
        shutil.copyfile(source, source_copy); shutil.copyfile(template, template_copy)
        if file_sha256(source) != file_sha256(source_copy) or file_sha256(template) != file_sha256(template_copy):
            raise RuntimeError("input copy hash mismatch")
        source_inv, target_inv = inventory(source_copy), inventory(template_copy)
        atomic_json(work / "source-inventory.json", source_inv)
        atomic_json(work / "target-inventory.json", target_inv)
        plan = read_json(args.plan) if args.plan else default_plan(case)
        if (work / "adaptation_plan.json").exists() and not args.plan:
            plan = read_json(work / "adaptation_plan.json")
        if not plan.get("page_evidence"):
            plan["page_evidence"] = default_page_evidence(source_inv, source)
            plan["evidence_allocation_mode"] = "actual_source_slide_default"
        atomic_json(work / "adaptation_plan.json", plan)
        result = populate_result(result, case, status="partial", sources=sources,
                                 uncertainty=["input inventories complete; adaptation/render/visual review pending"],
                                 changes=changes + [{"operation": "copy_and_inventory_inputs", "source": str(source), "template": str(template)}],
                                 artifacts={}, page_records=[])
        atomic_json(result_path, result)
        final_pptx = output / "final.pptx"
        adapter = Adapter(source_copy, template_copy, plan)
        adapted = adapter.adapt(final_pptx)
        time_validation = validate_time_plan(plan, adapted.page_records)
        evidence_validation = validate_page_evidence(plan, source, case_path, len(adapted.page_records))
        validation_errors = list(time_validation["errors"]) + list(evidence_validation["errors"])
        validation_warnings = list(time_validation["warnings"]) + list(evidence_validation["warnings"])
        validation_notes = list(time_validation.get("notes", [])) + list(evidence_validation.get("notes", []))
        for record in adapted.page_records:
            number = str(record["slide_number"])
            record["evidence"] = (plan.get("page_evidence") or {}).get(number, [])
            record["evidence_validated"] = any(x["slide_number"] == record["slide_number"] and x.get("verified")
                                               for x in evidence_validation["records"])
            record["declared_deviations"] = (plan.get("deviations") or {}).get(number, [])
        atomic_json(work / "adaptation_plan.json", plan)
        atomic_json(output / "time-validation.json", time_validation)
        atomic_json(output / "evidence-validation.json", evidence_validation)
        atomic_json(output / "page-records.json", adapted.page_records)
        atomic_json(output / "dependency-reconciliation.json", adapted.dependency_records)
        atomic_json(output / "adaptation-warnings.json", adapted.warnings + validation_warnings)
        closure["milestones"]["first_complete_editable_deck"] = {
            "at": now(), "elapsed_seconds": round(time.monotonic() - started_monotonic, 3),
            "pptx_sha256": file_sha256(final_pptx), "slides": len(adapted.page_records),
            "evidence_valid": evidence_validation["valid"], "time_valid": time_validation["valid"]}
        atomic_json(output / "closure.json", closure)
        changes.extend(adapted.changes)
        uncertainty = list(adapted.warnings) + validation_errors + validation_warnings + validation_notes
        current_pages = adapted.page_records
        artifacts.update({"pptx": str(final_pptx), "page_records": str(output / "page-records.json"),
                          "audit": str(output / "audit.json")})
        result = populate_result(result, case, status="partial", sources=sources,
                                 uncertainty=uncertainty + ["PDF/PNG and visual review pending"], changes=changes,
                                 artifacts=artifacts, page_records=adapted.page_records)
        atomic_json(result_path, result)
        if args.skip_render:
            closure["milestones"]["final_closure"] = {"at": now(), "elapsed_seconds": round(time.monotonic() - started_monotonic, 3),
                                                       "scope": "editable partial only; rendering intentionally pending"}
            atomic_json(output / "closure.json", closure)
            return 1 if validation_errors else 0
        render = render_deck(final_pptx, output, work, args.engine)
        closure["milestones"]["first_complete_scorable_draft"] = {
            "at": now(), "elapsed_seconds": round(time.monotonic() - started_monotonic, 3),
            "pptx_sha256": file_sha256(final_pptx), "pdf_sha256": render["pdf_sha256"], "png_count": len(render["png"])}
        atomic_json(output / "closure.json", closure)
        artifacts.update({"pdf": render["pdf"], "png": [x["path"] for x in render["png"]],
                          "version_record": str(output / "render-manifest.json")})
        structural = audit_structure(final_pptx, source_copy, template_copy, adapted.page_records,
                                     adapted.dependency_records, adapter.expected_count)
        extras = extra_presentations(output)
        if extras:
            structural["errors"].append("output directory contains additional presentation files besides final.pptx: " + ", ".join(extras))
        structural["errors"].extend(validation_errors)
        structural["warnings"].extend(validation_warnings)
        structural["evidence_validation"] = {"valid": evidence_validation["valid"], "coverage": evidence_validation["coverage"]}
        structural["time_validation"] = {"valid": time_validation["valid"], "mode": time_validation.get("mode"),
                                         "actual_total_seconds": time_validation.get("actual_total_seconds")}
        structural["warnings"].extend(audit_bbox(output / "render-text-bbox.html"))
        structural["warnings"].extend("font fallback: %s -> %s" % (x["requested"], x["matched"])
                                      for x in render.get("font_availability", []) if x.get("fallback"))
        if render["pdf_pages"] != structural["final_slide_count"] or len(render["png"]) != structural["final_slide_count"]:
            structural["errors"].append("PPTX/PDF/PNG page counts differ")
        if render["pptx_sha256"] != file_sha256(final_pptx) or render["pdf_sha256"] != file_sha256(output / "final.pdf"):
            structural["errors"].append("stale render hash: exported files do not match final PPTX/PDF")
        review_path = Path(args.visual_review).resolve() if args.visual_review else work / "visual-review.json"
        if review_path.exists():
            review = read_json(review_path)
        else:
            review = pending_visual_review(final_pptx)
            atomic_json(output / "visual-review.json", review)
        unchecked, visual_issues = validate_visual(review, structural["final_slide_count"])
        review["unchecked_slides"] = unchecked
        structural["visual_review"] = {"unchecked_slides": unchecked, "reported_issues": visual_issues,
                                       "complete": not unchecked and not visual_issues}
        structural["render"] = {"pdf_sha256": render["pdf_sha256"], "pdf_pages": render["pdf_pages"],
                                "png_count": len(render["png"]), "engine_version": render["engine_version"]}
        structural["structural_pass"] = not structural["errors"]
        atomic_json(output / "audit.json", structural)
        uncertainty.extend(x for x in structural["errors"] + structural["warnings"] if x not in uncertainty)
        if unchecked: uncertainty.append("visual/source/target review incomplete for slides: " + ",".join(map(str, unchecked)))
        uncertainty.extend(visual_issues)
        if plan.get("total_minutes"):
            uncertainty.append("per-page speaking times are planning estimates, not measured rehearsal timings")
        complete = structural["structural_pass"] and not structural["warnings"] and not adapted.warnings and not unchecked and not visual_issues and not plan.get("force_partial", False)
        status = "complete" if complete and not structural["errors"] else "partial"
        # Contract may only permit partial/complete/failed; do not claim complete with unresolved science evidence.
        if any("lack paper/source-locator evidence" in x for x in uncertainty): status = "partial"
        result = populate_result(result, case, status=status, sources=sources, uncertainty=uncertainty,
                                 changes=changes + [{"operation": "render_and_audit", "audit": str(output / "audit.json")}],
                                 artifacts=artifacts, page_records=adapted.page_records)
        atomic_json(result_path, result)
        version = {"case_id": case_identifier(case), "created_at": now(), "python": sys.version,
                   "source": str(source), "source_sha256": file_sha256(source), "template": str(template),
                   "template_sha256": file_sha256(template), "final_pptx_sha256": file_sha256(final_pptx),
                   "pdf_sha256": file_sha256(output / "final.pdf"), "libreoffice": render["engine_version"],
                   "status": status, "result_contract_fields": list(result.keys())}
        atomic_json(output / "version.json", version)
        closure["milestones"]["final_closure"] = {"at": now(), "elapsed_seconds": round(time.monotonic() - started_monotonic, 3),
                                                   "status": status, "repair_round": args.repair_round,
                                                   "structural_pass": structural["structural_pass"]}
        atomic_json(output / "closure.json", closure)
        print(json.dumps({"status": status, "pptx": str(final_pptx), "pdf": str(output / "final.pdf"),
                          "png_count": len(render["png"]), "errors": structural["errors"],
                          "unchecked_slides": unchecked}, ensure_ascii=False))
        return 1 if structural["errors"] else 0
    except Exception as exc:
        uncertainty.append("run stopped: %s: %s" % (type(exc).__name__, str(exc)))
        result = populate_result(result, case, status="partial", sources=sources, uncertainty=uncertainty,
                                 changes=changes + [{"operation": "exception", "type": type(exc).__name__}], artifacts=artifacts, page_records=current_pages)
        atomic_json(result_path, result)
        closure["milestones"]["final_closure"] = {"at": now(), "elapsed_seconds": round(time.monotonic() - started_monotonic, 3),
                                                   "status": "partial", "error": "%s: %s" % (type(exc).__name__, str(exc))}
        atomic_json(output / "closure.json", closure)
        print(json.dumps({"status": "partial", "error": str(exc), "result": str(result_path)}, ensure_ascii=False), file=sys.stderr)
        return 2


def audit_existing(args: argparse.Namespace) -> int:
    """Reopen an existing final package/PDF and optionally close visual review."""
    output, work = Path(args.output).resolve(), Path(args.work).resolve()
    case = read_json(args.case)
    result_path = output / "result.json"
    result = read_json(result_path) if result_path.exists() else initial_result(case, [], "audit initialized")
    pages = read_json(output / "page-records.json")
    dependencies = read_json(output / "dependency-reconciliation.json")
    plan = read_json(work / "adaptation_plan.json") if (work / "adaptation_plan.json").exists() else default_plan(case)
    adaptation_warnings_path = output / "adaptation-warnings.json"
    adaptation_warnings = read_json(adaptation_warnings_path) if adaptation_warnings_path.exists() else []
    expected = plan.get("exact_slide_count") or plan.get("exact_page_count") or plan.get("slide_count") or plan.get("page_count")
    final_pptx, final_pdf = output / "final.pptx", output / "final.pdf"
    time_validation = validate_time_plan(plan, pages)
    evidence_validation = validate_page_evidence(plan, Path(args.source).resolve(), Path(args.case).resolve(), len(pages))
    validation_errors = list(time_validation["errors"]) + list(evidence_validation["errors"])
    validation_warnings = list(time_validation["warnings"]) + list(evidence_validation["warnings"])
    validation_notes = list(time_validation.get("notes", [])) + list(evidence_validation.get("notes", []))
    for record in pages:
        record["evidence_validated"] = any(x["slide_number"] == record["slide_number"] and x.get("verified")
                                           for x in evidence_validation["records"])
    atomic_json(work / "adaptation_plan.json", plan)
    atomic_json(output / "time-validation.json", time_validation)
    atomic_json(output / "evidence-validation.json", evidence_validation)
    atomic_json(output / "page-records.json", pages)
    structural = audit_structure(final_pptx, args.source, args.template, pages, dependencies, expected)
    extras = extra_presentations(output)
    if extras:
        structural["errors"].append("output directory contains additional presentation files besides final.pptx: " + ", ".join(extras))
    structural["errors"].extend(validation_errors)
    structural["warnings"].extend(validation_warnings)
    structural["evidence_validation"] = {"valid": evidence_validation["valid"], "coverage": evidence_validation["coverage"]}
    structural["time_validation"] = {"valid": time_validation["valid"], "mode": time_validation.get("mode"),
                                     "actual_total_seconds": time_validation.get("actual_total_seconds")}
    structural["warnings"].extend(audit_bbox(output / "render-text-bbox.html"))
    render = read_json(output / "render-manifest.json")
    structural["warnings"].extend("font fallback: %s -> %s" % (x["requested"], x["matched"])
                                  for x in render.get("font_availability", []) if x.get("fallback"))
    png = sorted((output / "png").glob("slide-*.png"))
    if render.get("pptx_sha256") != file_sha256(final_pptx) or render.get("pdf_sha256") != file_sha256(final_pdf):
        structural["errors"].append("stale render hash: exported files do not match current final PPTX/PDF")
    if render.get("pdf_pages") != structural["final_slide_count"] or len(png) != structural["final_slide_count"]:
        structural["errors"].append("PPTX/PDF/PNG page counts differ")
    for item in render.get("png", []):
        path = Path(item["path"])
        if not path.exists() or file_sha256(path) != item["sha256"]:
            structural["errors"].append("missing or changed PNG: " + str(path))
    review_path = Path(args.visual_review).resolve() if args.visual_review else output / "visual-review.json"
    review = read_json(review_path) if review_path.exists() else pending_visual_review(final_pptx)
    unchecked, visual_issues = validate_visual(review, structural["final_slide_count"])
    review["unchecked_slides"] = unchecked
    atomic_json(output / "visual-review.json", review)
    structural["visual_review"] = {"unchecked_slides": unchecked, "reported_issues": visual_issues,
                                   "complete": not unchecked and not visual_issues}
    structural["render"] = {"pdf_sha256": render.get("pdf_sha256"), "pdf_pages": render.get("pdf_pages"),
                            "png_count": len(png), "engine_version": render.get("engine_version")}
    structural["structural_pass"] = not structural["errors"]
    atomic_json(output / "audit.json", structural)
    uncertainty = list(dict.fromkeys(structural["errors"] + structural["warnings"] + adaptation_warnings + visual_issues + validation_notes + list(plan.get("uncertainty", []))))
    if unchecked: uncertainty.append("visual/source/target review incomplete for slides: " + ",".join(map(str, unchecked)))
    evidence_missing = [str(x["slide_number"]) for x in pages if not x.get("evidence")]
    if evidence_missing: uncertainty.append("pages lack source-locator evidence: " + ",".join(evidence_missing))
    if plan.get("total_minutes"): uncertainty.append("per-page speaking times are planning estimates, not measured rehearsal timings")
    complete = not (structural["errors"] or structural["warnings"] or adaptation_warnings or unchecked or visual_issues or evidence_missing or plan.get("force_partial", False))
    status = "complete" if complete else "partial"
    artifacts = {"pptx": str(final_pptx), "pdf": str(final_pdf), "png": [str(x) for x in png],
                 "page_records": str(output / "page-records.json"), "audit": str(output / "audit.json"),
                 "version_record": str(output / "version.json")}
    sources = result.get("sources", []) if isinstance(result.get("sources", []), list) else []
    changes = result.get("change_records", []) if isinstance(result.get("change_records", []), list) else []
    changes.append({"operation": "reopen_and_audit", "at": now(), "status": status})
    result = populate_result(result, case, status=status, sources=sources, uncertainty=uncertainty,
                             changes=changes, artifacts=artifacts, page_records=pages)
    atomic_json(result_path, result)
    atomic_json(output / "version.json", {"case_id": case_identifier(case), "audited_at": now(),
                "python": sys.version, "final_pptx_sha256": file_sha256(final_pptx), "pdf_sha256": file_sha256(final_pdf),
                "libreoffice": render.get("engine_version"), "status": status, "result_contract_fields": list(result.keys())})
    closure_path = output / "closure.json"
    closure = read_json(closure_path) if closure_path.exists() else {"milestones": {}}
    closure["milestones"]["final_contract_audit"] = {"at": now(), "status": status,
                                                       "structural_pass": structural["structural_pass"],
                                                       "evidence_valid": evidence_validation["valid"], "time_valid": time_validation["valid"]}
    atomic_json(closure_path, closure)
    print(json.dumps({"status": status, "errors": structural["errors"], "warnings": structural["warnings"],
                      "unchecked_slides": unchecked, "visual_issues": visual_issues}, ensure_ascii=False))
    return 1 if structural["errors"] else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    inspect_cmd = sub.add_parser("inspect", help="inventory source and target OOXML without modifying either")
    inspect_cmd.add_argument("--source", required=True); inspect_cmd.add_argument("--template", required=True)
    inspect_cmd.add_argument("--output", required=True, help="directory for JSON inventories")
    run = sub.add_parser("run", help="adapt all slides, render PDF/PNG, and write dynamic result.json")
    run.add_argument("--case", required=True); run.add_argument("--task")
    run.add_argument("--source"); run.add_argument("--template"); run.add_argument("--plan"); run.add_argument("--visual-review")
    run.add_argument("--work", required=True); run.add_argument("--output", required=True)
    run.add_argument("--engine", default="libreoffice"); run.add_argument("--skip-render", action="store_true")
    run.add_argument("--repair-round", type=int, default=0, choices=[0, 1],
                     help="0 initial pass; 1 only after a concrete observed defect; later repair loops are rejected")
    render = sub.add_parser("render", help="fresh LibreOffice PDF and all-page PNG export")
    render.add_argument("--pptx", required=True); render.add_argument("--work", required=True); render.add_argument("--output", required=True)
    render.add_argument("--engine", default="libreoffice")
    audit = sub.add_parser("audit", help="reopen current PPTX/PDF/PNG, detect stale exports, and apply visual review")
    audit.add_argument("--case", required=True); audit.add_argument("--source", required=True); audit.add_argument("--template", required=True)
    audit.add_argument("--work", required=True); audit.add_argument("--output", required=True); audit.add_argument("--visual-review")
    args = parser.parse_args(argv)
    if args.command == "inspect":
        out = Path(args.output); out.mkdir(parents=True, exist_ok=True)
        atomic_json(out / "source-inventory.json", inventory(args.source))
        atomic_json(out / "target-inventory.json", inventory(args.template))
        print(json.dumps({"source": str(out / "source-inventory.json"), "target": str(out / "target-inventory.json")}))
        return 0
    if args.command == "run": return run_pipeline(args)
    if args.command == "audit": return audit_existing(args)
    if args.command == "render":
        manifest = render_deck(Path(args.pptx).resolve(), Path(args.output).resolve(), Path(args.work).resolve(), args.engine)
        print(json.dumps({"status": manifest["status"], "pages": manifest["pdf_pages"], "png": len(manifest["png"])}))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
