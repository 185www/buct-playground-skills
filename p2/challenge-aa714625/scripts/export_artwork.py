#!/usr/bin/env python3
"""Export a matplotlib Figure and preflight the actual file on disk.

Formal interface:
    export_artwork.py <要求.json> <作图脚本.py> <输出目录>

The user script is imported in a child process.  The parent process measures the
resulting artifact independently.  No input file is modified.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
import warnings
from datetime import datetime, timezone
from typing import Any


SCHEMA_VERSION = "1.0"
DEFAULT_TIMEOUT = 180.0
FORMAT_ALIASES = {
    "tif": "tiff", "tiff": "tiff", "pdf": "pdf", "eps": "eps",
    "ps": "eps", "postscript": "eps", "encapsulated-postscript": "eps",
}
EXTENSION_FORMATS = {".tif": "tiff", ".tiff": "tiff", ".pdf": "pdf", ".eps": "eps"}
METADATA_KEYS = {
    "case_id", "id", "output_contract", "result_contract", "contract", "title",
    "description", "notes", "metadata", "inputs", "source", "sources", "version",
    "timeout_seconds", "work_dir", "seed", "created_at", "task", "challenge_id",
}
CONTAINER_KEYS = {"requirements", "requirement", "spec", "specification", "export", "artwork", "output"}
ALIASES = {
    "file_name": "file_name", "filename": "file_name", "output_file": "file_name",
    "output_filename": "file_name", "target_file": "file_name",
    "format": "format", "file_format": "format", "output_format": "format",
    "physical_size": "physical_size", "page_size": "physical_size", "figure_size": "physical_size",
    "size": "physical_size", "figsize": "physical_size",
    "width": "width", "height": "height", "size_unit": "size_unit", "unit": "size_unit",
    "units": "size_unit", "dimension_unit": "size_unit",
    "width_in": "width_in", "width_inch": "width_in", "width_inches": "width_in",
    "height_in": "height_in", "height_inch": "height_in", "height_inches": "height_in",
    "width_mm": "width_mm", "height_mm": "height_mm", "width_cm": "width_cm", "height_cm": "height_cm",
    "width_pt": "width_pt", "height_pt": "height_pt",
    "dpi": "dpi", "resolution": "dpi", "resolution_dpi": "dpi", "output_dpi": "dpi",
    "color_mode": "color_mode", "colour_mode": "color_mode", "mode": "color_mode",
    "color_space": "color_mode", "colour_space": "color_mode", "colorspace": "color_mode",
    "compression": "compression", "tiff_compression": "compression", "compression_method": "compression",
    "font": "font", "fonts": "font", "font_family": "font_family", "typeface": "font_family",
    "font_size": "font_size", "font_size_pt": "font_size", "font_type": "font_type",
    "embed_fonts": "embed_fonts", "font_embedding": "embed_fonts", "fonts_embedded": "embed_fonts",
    "embedded_fonts": "embed_fonts", "font_embed": "embed_fonts",
    "transparent": "transparency", "transparency": "transparency", "alpha": "transparency",
    "background": "background", "background_color": "background", "facecolor": "background",
    "line_width": "line_width", "linewidth": "line_width", "line_widths": "line_width",
    "line_width_pt": "line_width", "min_line_width": "min_line_width", "minimum_line_width": "min_line_width",
    "min_line_width_pt": "min_line_width", "max_line_width": "max_line_width", "maximum_line_width": "max_line_width",
    "max_line_width_pt": "max_line_width",
    "file_size": "file_size", "filesize": "file_size", "file_size_limit": "file_size_max",
    "max_file_size": "file_size_max", "maximum_file_size": "file_size_max", "file_size_max": "file_size_max",
    "max_file_size_bytes": "file_size_max", "min_file_size": "file_size_min", "minimum_file_size": "file_size_min",
    "file_size_min": "file_size_min", "min_file_size_bytes": "file_size_min",
    "vector": "vector", "keep_vector": "vector", "preserve_vector": "vector", "vector_graphics": "vector",
    "min_image_dpi": "min_image_dpi", "min_embedded_dpi": "min_image_dpi", "minimum_image_dpi": "min_image_dpi",
    "embedded_image_dpi": "min_image_dpi", "auto_layout": "auto_layout", "allow_font_substitution": "allow_font_substitution",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def norm_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def json_dump(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".tmp-{uuid.uuid4().hex}")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def parse_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return float(value)
    if isinstance(value, str):
        match = re.search(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", value)
        if match:
            try:
                number = float(match.group(0))
                return number if math.isfinite(number) else None
            except ValueError:
                return None
    return None


def unit_from(value: Any, default: str = "in") -> str:
    if isinstance(value, str):
        match = re.search(r"(?i)(inches|inch|in|mm|cm|pt|points|px)\b", value)
        if match:
            return match.group(1).lower()
    return default


def length_inches(value: Any, default_unit: str = "in") -> float | None:
    number = parse_number(value)
    if number is None or number <= 0:
        return None
    unit = unit_from(value, default_unit)
    factors = {
        "in": 1.0, "inch": 1.0, "inches": 1.0,
        "mm": 1.0 / 25.4, "cm": 1.0 / 2.54,
        "pt": 1.0 / 72.0, "points": 1.0 / 72.0,
    }
    if unit not in factors:
        return None
    return number * factors[unit]


def length_points(value: Any, default_unit: str = "pt") -> float | None:
    number = parse_number(value)
    if number is None or number < 0:
        return None
    unit = unit_from(value, default_unit)
    factors = {
        "pt": 1.0, "points": 1.0, "in": 72.0, "inch": 72.0, "inches": 72.0,
        "mm": 72.0 / 25.4, "cm": 72.0 / 2.54,
    }
    return number * factors[unit] if unit in factors else None


def size_bytes(value: Any, default_unit: str = "B") -> int | None:
    number = parse_number(value)
    if number is None or number < 0:
        return None
    unit = default_unit
    if isinstance(value, str):
        match = re.search(r"(?i)(KiB|MiB|GiB|KB|MB|GB|bytes|byte|B)\b", value)
        if match:
            unit = match.group(1)
    factors = {
        "b": 1, "byte": 1, "bytes": 1,
        "kb": 1000, "mb": 1000**2, "gb": 1000**3,
        "kib": 1024, "mib": 1024**2, "gib": 1024**3,
    }
    factor = factors.get(unit.lower())
    return int(round(number * factor)) if factor is not None else None


def parse_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "yes", "required", "require", "on", "1", "preserve", "preserved", "transparent", "enabled"}:
            return True
        if lowered in {"false", "no", "none", "off", "0", "flatten", "flattened", "opaque", "disabled", "not_required"}:
            return False
    return None


def parse_dpi(value: Any) -> float | None:
    if isinstance(value, dict):
        for key in ("dpi", "x", "horizontal", "value", "resolution"):
            if key in value:
                return parse_number(value[key])
    if isinstance(value, (list, tuple)) and value:
        return parse_number(value[0])
    return parse_number(value)


def normalize_mode(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().upper().replace("-", "").replace("_", "")
    aliases = {
        "RGB": "RGB", "RGBA": "RGBA", "CMYK": "CMYK", "GRAY": "L", "GREY": "L",
        "GRAYSCALE": "L", "GREYSCALE": "L", "L": "L", "MONOCHROME": "1", "BITONAL": "1", "1": "1",
        "DEVICERGB": "RGB", "DEVICECMYK": "CMYK", "DEVICEGRAY": "L",
    }
    return aliases.get(text, str(value).strip())


def normalize_compression(value: Any, fmt: str) -> Any:
    if isinstance(value, dict):
        value = value.get("method", value.get("name", value.get("type", value.get("level"))))
    if value is None:
        return None
    if fmt == "pdf":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            level = int(value)
            return level if 0 <= level <= 9 else "unsupported"
        text = str(value).strip().lower()
        if text in {"none", "off", "false", "uncompressed", "0"}:
            return 0
        if text in {"flate", "deflate", "zlib", "true", "on", "compressed"}:
            return 6
        if text.isdigit() and 0 <= int(text) <= 9:
            return int(text)
        return "unsupported"
    if fmt == "eps":
        if str(value).strip().lower() in {"none", "off", "false", "uncompressed"}:
            return "none"
        return "unsupported"
    text = str(value).strip().lower().replace("-", "_")
    aliases = {
        "none": "raw", "off": "raw", "false": "raw", "uncompressed": "raw", "raw": "raw",
        "lzw": "tiff_lzw", "tiff_lzw": "tiff_lzw",
        "deflate": "tiff_adobe_deflate", "adobe_deflate": "tiff_adobe_deflate", "tiff_adobe_deflate": "tiff_adobe_deflate",
        "tiff_deflate": "tiff_deflate", "packbits": "packbits", "tiff_packbits": "packbits",
        "jpeg": "jpeg", "jpg": "jpeg", "tiff_jpeg": "jpeg",
    }
    return aliases.get(text, "unsupported")


def _size_from_value(value: Any, default_unit: str) -> tuple[float | None, float | None]:
    if isinstance(value, dict):
        unit = str(value.get("unit", value.get("units", default_unit)))
        width = value.get("width", value.get("w"))
        height = value.get("height", value.get("h"))
        return length_inches(width, unit), length_inches(height, unit)
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        return length_inches(value[0], default_unit), length_inches(value[1], default_unit)
    if isinstance(value, str):
        match = re.match(
            r"^\s*([-+0-9.eE]+)\s*(?:[x×,]\s*)([-+0-9.eE]+)\s*([A-Za-z]*)\s*$", value
        )
        if match:
            unit = match.group(3) or default_unit
            return length_inches(match.group(1) + unit, unit), length_inches(match.group(2) + unit, unit)
    return None, None


def parse_requirements(config: dict[str, Any]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    locations: dict[str, str] = {}
    unknown: list[str] = []
    case_id = config.get("case_id")
    output_contract = config.get("output_contract", config.get("result_contract"))
    if output_contract is None and isinstance(config.get("contract"), (dict, list)):
        output_contract = config["contract"]

    def walk(mapping: dict[str, Any], prefix: str = "") -> None:
        for original_key, value in mapping.items():
            key = norm_key(original_key)
            path = f"{prefix}.{original_key}" if prefix else str(original_key)
            if key in CONTAINER_KEYS and isinstance(value, dict):
                walk(value, path)
                continue
            if key == "output" and isinstance(value, str):
                key = "file_name"
            if key in METADATA_KEYS:
                if key == "case_id":
                    case_id_local = value
                    nonlocal_case_id[0] = case_id_local
                return_value = None
                continue
            canonical = ALIASES.get(key)
            if canonical is None:
                unknown.append(path)
                continue
            if canonical in values and values[canonical] != value:
                unknown.append(path + " (conflicting alias)")
            else:
                values[canonical] = value
                locations[canonical] = path

    nonlocal_case_id = [case_id]
    walk(config)
    case_id = nonlocal_case_id[0]
    errors: list[str] = []
    file_name = values.get("file_name")
    if file_name is not None:
        file_name = str(file_name)
        if not file_name or Path(file_name).name != file_name or file_name in {".", ".."} or "\x00" in file_name:
            errors.append("file_name must be a non-empty basename inside the output directory")
    explicit_format = FORMAT_ALIASES.get(str(values.get("format", "")).strip().lower())
    suffix_format = EXTENSION_FORMATS.get(Path(file_name).suffix.lower()) if isinstance(file_name, str) else None
    if values.get("format") is not None and explicit_format is None:
        errors.append(f"unsupported target format: {values.get('format')!r}")
    if explicit_format and suffix_format and explicit_format != suffix_format:
        errors.append("file_name extension conflicts with the requested format")
    fmt = explicit_format or suffix_format
    if not fmt:
        errors.append("target format must be declared or unambiguously inferred from .tif/.tiff/.pdf/.eps")

    default_unit = str(values.get("size_unit", "in"))
    width = height = None
    if "physical_size" in values:
        width, height = _size_from_value(values["physical_size"], default_unit)
    for key, factor in (("in", 1.0), ("mm", 1 / 25.4), ("cm", 1 / 2.54), ("pt", 1 / 72.0)):
        w_key, h_key = f"width_{key}", f"height_{key}"
        if w_key in values:
            number = parse_number(values[w_key])
            width = number * factor if number is not None and number > 0 else None
        if h_key in values:
            number = parse_number(values[h_key])
            height = number * factor if number is not None and number > 0 else None
    if "width" in values:
        width = length_inches(values["width"], default_unit)
    if "height" in values:
        height = length_inches(values["height"], default_unit)
    if ("width" in values or "physical_size" in values) and (width is None or width <= 0):
        errors.append("invalid or unsupported required width")
    if ("height" in values or "physical_size" in values) and (height is None or height <= 0):
        errors.append("invalid or unsupported required height")

    dpi = parse_dpi(values.get("dpi"))
    if "dpi" in values and (dpi is None or dpi <= 0):
        errors.append("invalid required DPI")

    font_value = values.get("font")
    font_family = values.get("font_family")
    embed_fonts = values.get("embed_fonts")
    font_type = values.get("font_type")
    font_size = values.get("font_size")
    if isinstance(font_value, str):
        font_family = font_family or font_value
    elif isinstance(font_value, dict):
        font_family = font_family or font_value.get("family", font_value.get("name"))
        embed_fonts = embed_fonts if embed_fonts is not None else font_value.get("embed", font_value.get("embedded"))
        font_type = font_type if font_type is not None else font_value.get("type", font_value.get("fonttype"))
        font_size = font_size if font_size is not None else font_value.get("size_pt", font_value.get("size"))
    embed_fonts = parse_bool(embed_fonts)
    if font_type is not None:
        match = re.search(r"(?:type\s*)?(3|42)\b", str(font_type), re.I)
        font_type = int(match.group(1)) if match else None
        if font_type is None:
            errors.append("unsupported font_type; Matplotlib supports Type 3 or Type 42")
    font_size_pt = length_points(font_size, "pt") if font_size is not None else None

    transparency_value = values.get("transparency")
    transparency_policy = None
    if isinstance(transparency_value, dict):
        policy = transparency_value.get("policy", transparency_value.get("mode"))
        enabled = transparency_value.get("enabled", transparency_value.get("required", transparency_value.get("preserve")))
        transparency_policy = str(policy).lower() if policy is not None else None
        transparent = parse_bool(enabled) if enabled is not None else parse_bool(policy)
        if "background" in transparency_value and "background" not in values:
            values["background"] = transparency_value["background"]
    else:
        transparent = parse_bool(transparency_value)
        transparency_policy = str(transparency_value).lower() if isinstance(transparency_value, str) else None
    background = values.get("background", "white")

    def line_requirement() -> dict[str, Any] | None:
        result: dict[str, Any] = {}
        raw = values.get("line_width")
        if isinstance(raw, dict):
            unit = str(raw.get("unit", raw.get("units", "pt")))
            for key in ("exact", "value", "width", "nominal"):
                if key in raw:
                    result["exact_pt"] = length_points(raw[key], unit)
                    break
            for key in ("min", "minimum", "min_pt"):
                if key in raw:
                    result["min_pt"] = length_points(raw[key], unit)
                    break
            for key in ("max", "maximum", "max_pt"):
                if key in raw:
                    result["max_pt"] = length_points(raw[key], unit)
                    break
        elif raw is not None:
            result["exact_pt"] = length_points(raw, "pt")
        for source, target in (("min_line_width", "min_pt"), ("max_line_width", "max_pt")):
            if source in values:
                result[target] = length_points(values[source], "pt")
        for bound in ("exact_pt", "min_pt", "max_pt"):
            if bound in result and result[bound] is None:
                errors.append(f"invalid line width requirement: {bound}")
        return result or None

    file_size: dict[str, int] = {}
    raw_size = values.get("file_size")
    if isinstance(raw_size, dict):
        unit = str(raw_size.get("unit", "B"))
        for keys, target in ((("max", "maximum", "max_bytes", "upper"), "max_bytes"),
                             (("min", "minimum", "min_bytes", "lower"), "min_bytes"),
                             (("exact", "bytes", "value"), "exact_bytes")):
            for key in keys:
                if key in raw_size:
                    parsed = int(raw_size[key]) if key.endswith("bytes") else size_bytes(raw_size[key], unit)
                    if parsed is not None:
                        file_size[target] = parsed
                    break
        if "comparison" in raw_size and "value" in raw_size:
            comparison = str(raw_size["comparison"])
            parsed = size_bytes(raw_size["value"], unit)
            if parsed is not None:
                if comparison in {"<=", "max", "at_most"}:
                    file_size["max_bytes"] = parsed
                elif comparison in {">=", "min", "at_least"}:
                    file_size["min_bytes"] = parsed
                elif comparison in {"=", "==", "exact"}:
                    file_size["exact_bytes"] = parsed
    elif raw_size is not None:
        parsed = size_bytes(raw_size)
        if parsed is not None:
            file_size["max_bytes"] = parsed
    for key, target in (("file_size_max", "max_bytes"), ("file_size_min", "min_bytes")):
        if key in values:
            parsed = size_bytes(values[key])
            if parsed is not None:
                file_size[target] = parsed
    if (raw_size is not None or "file_size_max" in values or "file_size_min" in values) and not file_size:
        errors.append("invalid or unsupported file size requirement")

    vector = parse_bool(values.get("vector"))
    min_image_dpi = parse_dpi(values.get("min_image_dpi"))
    auto_layout = parse_bool(values.get("auto_layout"))
    allow_font_substitution = parse_bool(values.get("allow_font_substitution"))
    timeout = parse_number(config.get("timeout_seconds", DEFAULT_TIMEOUT))
    if timeout is None or timeout <= 0:
        timeout = DEFAULT_TIMEOUT

    return {
        "file_name": file_name,
        "format": fmt,
        "width_in": width,
        "height_in": height,
        "dpi": dpi,
        "color_mode": normalize_mode(values.get("color_mode")) if "color_mode" in values else None,
        "compression": normalize_compression(values.get("compression"), fmt) if "compression" in values and fmt else values.get("compression"),
        "font_family": str(font_family) if font_family is not None else None,
        "font_size_pt": font_size_pt,
        "font_type": font_type,
        "embed_fonts": embed_fonts,
        "transparent": transparent,
        "transparency_policy": transparency_policy,
        "background": background,
        "line_width": line_requirement(),
        "file_size": file_size or None,
        "vector": vector,
        "min_image_dpi": min_image_dpi,
        "auto_layout": auto_layout,
        "allow_font_substitution": allow_font_substitution,
        "case_id": case_id,
        "output_contract": output_contract,
        "timeout_seconds": timeout,
        "unknown": unknown,
        "errors": errors,
        "locations": locations,
        "raw_values": values,
    }


def detect_format(path: Path) -> str | None:
    try:
        with path.open("rb") as handle:
            header = handle.read(4096)
    except OSError:
        return None
    if header.startswith((b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")):
        return "tiff"
    if header.startswith(b"%PDF-"):
        return "pdf"
    if header.startswith(b"%!PS-Adobe") and (b"EPSF-" in header or path.suffix.lower() == ".eps"):
        return "eps"
    return None


def _module_versions() -> dict[str, str]:
    versions: dict[str, str] = {"python": sys.version.split()[0]}
    for name in ("matplotlib", "PIL", "numpy", "pypdf"):
        try:
            module = __import__(name)
            versions[name] = str(getattr(module, "__version__", "available"))
        except Exception as exc:
            versions[name] = f"unavailable: {type(exc).__name__}"
    return versions


def _write_worker_diag(path: Path, diag: dict[str, Any]) -> None:
    try:
        json_dump(path, diag)
    except Exception:
        traceback.print_exc()


def _text_bounds(fig: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    canvas = fig.bbox
    records: list[dict[str, Any]] = []
    outside: list[dict[str, Any]] = []
    tick_label_active: dict[int, bool] = {}
    for axes in fig.axes:
        for axis in (getattr(axes, "xaxis", None), getattr(axes, "yaxis", None)):
            if axis is None:
                continue
            try:
                lower, upper = sorted(float(value) for value in axis.get_view_interval())
                ticks = list(axis.get_major_ticks()) + list(axis.get_minor_ticks())
                for tick in ticks:
                    location = float(tick.get_loc())
                    active = bool(tick.get_visible()) and lower - 1e-12 <= location <= upper + 1e-12
                    for label in (tick.label1, tick.label2):
                        tick_label_active[id(label)] = active and label.get_visible()
            except Exception:
                continue
    for text in fig.findobj(match=lambda artist: artist.__class__.__name__ == "Text"):
        if not text.get_visible() or not text.get_text() or tick_label_active.get(id(text)) is False:
            continue
        try:
            box = text.get_window_extent(renderer=renderer)
            record = {
                "text": text.get_text(),
                "bbox_px": [float(box.x0), float(box.y0), float(box.x1), float(box.y1)],
            }
            records.append(record)
            tolerance = 0.05
            if box.x0 < canvas.x0 - tolerance or box.y0 < canvas.y0 - tolerance or box.x1 > canvas.x1 + tolerance or box.y1 > canvas.y1 + tolerance:
                outside.append(record)
        except Exception as exc:
            outside.append({"text": text.get_text(), "error": f"{type(exc).__name__}: {exc}"})
    return records, outside


def _fit_outside_text(fig: Any, outside: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reduce only measured overflowing text; never crop or discard content."""
    targets = {item.get("text") for item in outside if item.get("text")}
    if not targets:
        return []
    changes: list[dict[str, Any]] = []
    original_layout_engine = fig.get_layout_engine()
    if original_layout_engine is not None:
        fig.set_layout_engine(None)
    fig.canvas.draw()
    for text in fig.findobj(match=lambda artist: artist.__class__.__name__ == "Text"):
        if not text.get_visible() or not text.get_text():
            continue
        try:
            renderer = fig.canvas.get_renderer()
            box = text.get_window_extent(renderer=renderer)
            if text.get_text() not in targets:
                continue
            tolerance = 0.05
            if not (box.x0 < fig.bbox.x0 - tolerance or box.y0 < fig.bbox.y0 - tolerance or
                    box.x1 > fig.bbox.x1 + tolerance or box.y1 > fig.bbox.y1 + tolerance):
                continue
            original_size = float(text.get_fontsize())
            size = original_size
            for _iteration in range(10):
                box = text.get_window_extent(renderer=fig.canvas.get_renderer())
                horizontal_excess = max(0.0, float(fig.bbox.x0) + 2.0 - float(box.x0)) + max(0.0, float(box.x1) - float(fig.bbox.x1) + 2.0)
                vertical_excess = max(0.0, float(fig.bbox.y0) + 2.0 - float(box.y0)) + max(0.0, float(box.y1) - float(fig.bbox.y1) + 2.0)
                if horizontal_excess <= 0.0 and vertical_excess <= 0.0:
                    break
                scale = 1.0
                if horizontal_excess > 0.0:
                    scale = min(scale, max(0.1, (float(box.width) - horizontal_excess - 2.0) / max(float(box.width), 1.0)))
                if vertical_excess > 0.0:
                    scale = min(scale, max(0.1, (float(box.height) - vertical_excess - 2.0) / max(float(box.height), 1.0)))
                if size <= 6.0:
                    break
                new_size = max(6.0, size * scale * 0.96)
                if new_size >= size - 0.01:
                    break
                text.set_fontsize(new_size)
                size = new_size
                fig.canvas.draw()
            if size < original_size:
                changes.append({"text": text.get_text(), "from_pt": original_size, "to_pt": size})
        except Exception:
            continue
    if original_layout_engine is not None:
        fig.set_layout_engine(original_layout_engine)
    return changes


def _line_widths(fig: Any) -> tuple[list[float], list[dict[str, Any]]]:
    from matplotlib.collections import Collection
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from matplotlib.spines import Spine

    records: list[dict[str, Any]] = []
    seen: set[int] = set()
    for artist in fig.findobj():
        if id(artist) in seen or not getattr(artist, "get_visible", lambda: True)():
            continue
        if isinstance(artist, (Line2D, Spine, Patch, Collection)):
            seen.add(id(artist))
            try:
                raw = artist.get_linewidths() if isinstance(artist, Collection) else artist.get_linewidth()
                values = list(raw) if isinstance(raw, (list, tuple)) or hasattr(raw, "tolist") and getattr(raw, "ndim", 0) else [raw]
                if hasattr(raw, "tolist") and getattr(raw, "ndim", 0) == 0:
                    values = [raw.item()]
                widths = [float(item) for item in values]
                if widths:
                    records.append({"artist": artist.__class__.__name__, "widths_pt": widths})
            except Exception:
                continue
    all_widths = [width for record in records for width in record["widths_pt"] if width > 0]
    return all_widths, records


def _set_line_widths(fig: Any, requirement: dict[str, Any] | None) -> list[str]:
    if not requirement:
        return []
    from matplotlib.collections import Collection
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from matplotlib.spines import Spine

    changes: list[str] = []
    seen: set[int] = set()
    for artist in fig.findobj():
        if id(artist) in seen or not isinstance(artist, (Line2D, Spine, Patch, Collection)):
            continue
        seen.add(id(artist))
        try:
            raw = artist.get_linewidths() if isinstance(artist, Collection) else artist.get_linewidth()
            values = list(raw) if hasattr(raw, "__iter__") and not isinstance(raw, (str, bytes)) else [raw]
            updated = []
            for item in values:
                width = float(item)
                new_width = width
                if width == 0 and requirement.get("exact_pt") is None:
                    updated.append(0.0)
                    continue
                if requirement.get("exact_pt") is not None:
                    new_width = float(requirement["exact_pt"])
                if requirement.get("min_pt") is not None:
                    new_width = max(new_width, float(requirement["min_pt"]))
                if requirement.get("max_pt") is not None:
                    new_width = min(new_width, float(requirement["max_pt"]))
                updated.append(new_width)
            if updated != [float(item) for item in values]:
                if isinstance(artist, Collection):
                    artist.set_linewidths(updated)
                else:
                    artist.set_linewidth(updated[0] if len(updated) == 1 else updated)
                changes.append(f"{artist.__class__.__name__}: linewidth pt {values} -> {updated}")
        except Exception as exc:
            changes.append(f"linewidth adjustment failed for {artist.__class__.__name__}: {type(exc).__name__}: {exc}")
    return changes


def _flatten_vector_alpha(fig: Any, background: Any) -> dict[str, Any]:
    """Composite artist RGBA colors over an opaque background without rasterizing paths."""
    import numpy as np
    from matplotlib.colors import to_rgba

    background_rgba = np.array(to_rgba("white" if background in (None, "none") else background), dtype=float)
    if background_rgba[3] < 1:
        background_rgba[:3] = background_rgba[:3] * background_rgba[3] + (1.0 - background_rgba[3])
        background_rgba[3] = 1.0

    def composite(color: Any, artist_alpha: float = 1.0) -> tuple[float, float, float, float]:
        rgba = np.array(to_rgba(color), dtype=float)
        alpha = float(np.clip(rgba[3] * artist_alpha, 0.0, 1.0))
        rgb = rgba[:3] * alpha + background_rgba[:3] * (1.0 - alpha)
        return (float(rgb[0]), float(rgb[1]), float(rgb[2]), 1.0)

    changed = 0
    errors: list[str] = []
    seen: set[int] = set()
    for artist in fig.findobj():
        if id(artist) in seen:
            continue
        seen.add(id(artist))
        try:
            alpha = artist.get_alpha() if hasattr(artist, "get_alpha") else None
            artist_alpha = float(alpha) if isinstance(alpha, (int, float)) else 1.0
            if artist.__class__.__name__ == "AxesImage":
                if alpha is not None:
                    array = image_array = artist.get_array()
                    if getattr(image_array, "ndim", 0) == 2:
                        rgba = artist.cmap(artist.norm(image_array))
                    else:
                        rgba = np.asarray(image_array, dtype=float)
                        if np.issubdtype(np.asarray(image_array).dtype, np.integer):
                            rgba = rgba / np.iinfo(np.asarray(image_array).dtype).max
                        if rgba.shape[-1] == 3:
                            rgba = np.concatenate([rgba, np.ones(rgba.shape[:2] + (1,))], axis=-1)
                    alpha_array = np.broadcast_to(np.asarray(alpha, dtype=float), rgba.shape[:2])
                    combined = rgba[..., 3] * alpha_array
                    rgb = rgba[..., :3] * combined[..., None] + background_rgba[:3] * (1.0 - combined[..., None])
                    artist.set_array(np.clip(rgb, 0.0, 1.0))
                    artist.set_alpha(None)
                    changed += 1
                continue
            if hasattr(artist, "get_facecolors") and hasattr(artist, "set_facecolor"):
                colors = artist.get_facecolors()
                if len(colors):
                    artist.set_facecolor([composite(color) for color in colors])
                    changed += 1
            elif hasattr(artist, "get_facecolor") and hasattr(artist, "set_facecolor"):
                artist.set_facecolor(composite(artist.get_facecolor()))
            if hasattr(artist, "get_edgecolors") and hasattr(artist, "set_edgecolor"):
                colors = artist.get_edgecolors()
                if len(colors):
                    artist.set_edgecolor([composite(color) for color in colors])
            elif hasattr(artist, "get_edgecolor") and hasattr(artist, "set_edgecolor"):
                artist.set_edgecolor(composite(artist.get_edgecolor()))
            if artist.__class__.__name__ == "Line2D":
                artist.set_color(composite(artist.get_color(), artist_alpha))
                changed += 1
            elif artist.__class__.__name__ == "Text":
                artist.set_color(composite(artist.get_color(), artist_alpha))
            if alpha is not None and hasattr(artist, "set_alpha"):
                artist.set_alpha(1.0)
        except Exception as exc:
            errors.append(f"{artist.__class__.__name__}: {type(exc).__name__}: {exc}")
    return {"success": not errors, "background": background_rgba.tolist(), "changed_artists": changed, "errors": errors}


def _image_diagnostics(fig: Any) -> list[dict[str, Any]]:
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    images: list[dict[str, Any]] = []
    for axes in fig.axes:
        for image in axes.images:
            try:
                array = image.get_array()
                shape = list(array.shape)
                source_h, source_w = int(shape[0]), int(shape[1])
                box = image.get_window_extent(renderer=renderer)
                width_in = float(box.width) / float(fig.dpi)
                height_in = float(box.height) / float(fig.dpi)
                images.append({
                    "source_pixels": [source_w, source_h],
                    "display_inches": [width_in, height_in],
                    "effective_dpi": [source_w / width_in if width_in > 0 else None, source_h / height_in if height_in > 0 else None],
                    "interpolation": str(image.get_interpolation()),
                    "rasterized": bool(image.get_rasterized()),
                })
            except Exception as exc:
                images.append({"error": f"{type(exc).__name__}: {exc}"})
    return images


def _font_diagnostics(fig: Any) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for text in fig.findobj(match=lambda artist: artist.__class__.__name__ == "Text"):
        if not text.get_visible() or not text.get_text():
            continue
        try:
            prop = text.get_fontproperties()
            key = repr(prop)
            if key in seen:
                continue
            seen.add(key)
            from matplotlib import font_manager
            try:
                resolved = font_manager.findfont(prop, fallback_to_default=False)
                fallback = False
            except Exception:
                resolved = font_manager.findfont(prop, fallback_to_default=True)
                fallback = True
            records.append({
                "requested_family": list(prop.get_family()),
                "requested_file": prop.get_file(),
                "resolved_file": resolved,
                "fallback": fallback,
                "size_pt": float(text.get_fontsize()),
            })
        except Exception as exc:
            records.append({"error": f"{type(exc).__name__}: {exc}"})
    return records


def worker_main(spec: dict[str, Any], script_path: Path, output_dir: Path, diag_path: Path) -> int:
    diag: dict[str, Any] = {
        "started_at": utc_now(), "script_path": str(script_path.resolve()),
        "script_sha256": sha256_file(script_path), "output_dir": str(output_dir.resolve()),
        "changes": [], "warnings": [], "success": False,
    }
    try:
        import matplotlib
        matplotlib.use("Agg", force=True)
        matplotlib.rcParams["pdf.fonttype"] = spec.get("font_type") or 42
        matplotlib.rcParams["ps.fonttype"] = spec.get("font_type") or 42
        if spec.get("format") == "pdf" and isinstance(spec.get("compression"), int):
            matplotlib.rcParams["pdf.compression"] = int(spec["compression"])
        if spec.get("font_family"):
            matplotlib.rcParams["font.family"] = [spec["font_family"]]
        import matplotlib.pyplot as plt  # noqa: F401
        from matplotlib.figure import Figure

        output_dir.mkdir(parents=True, exist_ok=True)
        artifact = output_dir / spec["file_name"]
        diag["import_path"] = str(script_path.resolve())
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            module_name = f"artwork_user_{uuid.uuid4().hex}"
            module_spec = importlib.util.spec_from_file_location(module_name, script_path)
            if module_spec is None or module_spec.loader is None:
                raise ImportError(f"cannot create import specification for {script_path}")
            module = importlib.util.module_from_spec(module_spec)
            sys.modules[module_name] = module
            sys.path.insert(0, str(script_path.resolve().parent))
            try:
                module_spec.loader.exec_module(module)
            finally:
                with contextlib.suppress(ValueError):
                    sys.path.remove(str(script_path.resolve().parent))
            if not hasattr(module, "make_figure") or not callable(module.make_figure):
                raise AttributeError("user module does not define callable make_figure()")
            fig = module.make_figure()
            if not isinstance(fig, Figure):
                raise TypeError(f"make_figure() returned {type(fig).__name__}, not matplotlib.figure.Figure")

            fmt = spec["format"]
            dpi = float(spec.get("dpi") or fig.dpi)
            original_size = list(fig.get_size_inches())
            width = spec.get("width_in") or float(original_size[0])
            height = spec.get("height_in") or float(original_size[1])
            target_pixels = None
            actual_size = [float(width), float(height)]
            if fmt == "tiff":
                target_pixels = [int(round(float(width) * dpi)), int(round(float(height) * dpi))]
                actual_size = [target_pixels[0] / dpi, target_pixels[1] / dpi]
            frozen_source_layout = False
            size_changed = [float(v) for v in original_size] != actual_size
            if size_changed and fig.get_layout_engine() is not None:
                fig.canvas.draw()
                fig.set_layout_engine(None)
                frozen_source_layout = True
                diag["changes"].append({"kind": "layout", "description": "source-size layout realized once and relative Axes geometry frozen before physical resizing"})
            fig.set_size_inches(actual_size[0], actual_size[1], forward=True)
            fig.set_dpi(dpi)
            if [float(v) for v in original_size] != actual_size:
                diag["changes"].append({"kind": "physical_size", "from_inches": original_size, "to_inches": actual_size,
                                        "quantized_to_pixels": target_pixels})

            if spec.get("font_family") or spec.get("font_size_pt"):
                for text in fig.findobj(match=lambda artist: artist.__class__.__name__ == "Text"):
                    if spec.get("font_family"):
                        text.set_fontfamily(spec["font_family"])
                    if spec.get("font_size_pt"):
                        text.set_fontsize(float(spec["font_size_pt"]))
                diag["changes"].append({"kind": "font", "family": spec.get("font_family"), "size_pt": spec.get("font_size_pt")})
            linewidth_changes = _set_line_widths(fig, spec.get("line_width"))
            diag["changes"].extend({"kind": "linewidth", "description": item} for item in linewidth_changes)

            flatten_requested = (fmt == "eps" and not bool(spec.get("transparent"))) or (
                fmt == "pdf" and spec.get("transparent") is False
            )
            if flatten_requested:
                flattening = _flatten_vector_alpha(fig, spec.get("background") or "white")
                diag["transparency_flattening"] = flattening
                diag["changes"].append({"kind": "transparency_flattening", **flattening})

            text_records, outside = _text_bounds(fig)
            if outside and spec.get("auto_layout") is not False and not frozen_source_layout and fig.get_layout_engine() is None:
                try:
                    fig.tight_layout()
                    diag["changes"].append({"kind": "layout", "description": "tight_layout applied once because text extended beyond the fixed canvas"})
                    text_records, outside = _text_bounds(fig)
                except Exception as exc:
                    diag["warnings"].append(f"layout adjustment failed: {type(exc).__name__}: {exc}")
            if outside and spec.get("auto_layout") is not False and spec.get("font_size_pt") is None:
                font_fits = _fit_outside_text(fig, outside)
                if font_fits:
                    diag["changes"].extend({"kind": "font_fit", **item} for item in font_fits)
                    text_records, outside = _text_bounds(fig)
            diag["text_records"] = text_records
            diag["text_outside_canvas"] = outside
            widths, width_records = _line_widths(fig)
            diag["line_widths_pt"] = widths
            diag["line_width_records"] = width_records
            diag["images"] = _image_diagnostics(fig)
            diag["fonts"] = _font_diagnostics(fig)
            diag["figure_size_inches"] = list(fig.get_size_inches())
            diag["figure_dpi"] = float(fig.dpi)
            diag["target_pixels"] = target_pixels
            diag["native_image_count"] = len(diag["images"])
            diag["vector_artist_count"] = sum(
                1 for artist in fig.findobj()
                if artist.__class__.__name__ in {"Line2D", "PathCollection", "PolyCollection", "FillBetweenPolyCollection", "Patch", "Spine"}
                and getattr(artist, "get_visible", lambda: True)()
            )
            diag["rasterized_vector_count"] = sum(
                1 for artist in fig.findobj()
                if getattr(artist, "get_rasterized", lambda: False)() and artist.__class__.__name__ != "AxesImage"
            )

            transparent = bool(spec.get("transparent"))
            facecolor = spec.get("background") or "white"
            if transparent and str(spec.get("transparency_policy", "")).lower() not in {"flatten", "opaque"}:
                save_transparent = True
                save_facecolor = "none"
            else:
                save_transparent = False
                save_facecolor = facecolor
            diag["save_policy"] = {"transparent": save_transparent, "facecolor": save_facecolor, "dpi": dpi,
                                   "bbox_inches": None, "format": fmt}

            if fmt == "tiff":
                from PIL import Image
                temporary = diag_path.parent / f"matplotlib-{uuid.uuid4().hex}.tiff"
                compression = spec.get("compression") or "raw"
                if compression == "unsupported":
                    raise ValueError("unsupported TIFF compression requirement")
                pil_kwargs = {"compression": compression}
                fig.savefig(temporary, format="tiff", dpi=dpi, transparent=save_transparent,
                            facecolor=save_facecolor, edgecolor="none", pil_kwargs=pil_kwargs)
                with Image.open(temporary) as source:
                    source.load()
                    requested_mode = spec.get("color_mode")
                    target_mode = requested_mode or ("RGBA" if save_transparent else "RGB")
                    if target_mode not in {"RGB", "RGBA", "CMYK", "L", "1"}:
                        raise ValueError(f"unsupported TIFF color mode: {target_mode}")
                    if target_mode == "RGBA":
                        converted = source.convert("RGBA")
                    else:
                        rgba = source.convert("RGBA")
                        background = Image.new("RGBA", rgba.size, facecolor if facecolor != "none" else "white")
                        background.alpha_composite(rgba)
                        flattened = background.convert("RGB")
                        converted = flattened if target_mode == "RGB" else flattened.convert(target_mode)
                    converted.save(artifact, format="TIFF", compression=compression, dpi=(dpi, dpi))
                    diag["changes"].append({"kind": "color_conversion", "from": source.mode, "to": converted.mode})
                temporary.unlink(missing_ok=True)
            elif fmt in {"pdf", "eps"}:
                if spec.get("compression") == "unsupported":
                    raise ValueError(f"unsupported {fmt.upper()} compression requirement")
                fig.savefig(artifact, format=fmt, dpi=dpi, transparent=save_transparent,
                            facecolor=save_facecolor, edgecolor="none")
            else:
                raise ValueError(f"unsupported export format: {fmt}")
            diag["warnings"].extend(str(item.message) for item in caught)
            diag["artifact_path"] = str(artifact.resolve())
            diag["artifact_sha256"] = sha256_file(artifact)
            diag["artifact_bytes"] = artifact.stat().st_size
            diag["success"] = True
            diag["ended_at"] = utc_now()
            _write_worker_diag(diag_path, diag)
            return 0
    except Exception as exc:
        diag["error"] = f"{type(exc).__name__}: {exc}"
        diag["traceback"] = traceback.format_exc()
        diag["ended_at"] = utc_now()
        try:
            diag["warnings"].extend(str(item.message) for item in caught)  # type: ignore[name-defined]
        except Exception:
            pass
        _write_worker_diag(diag_path, diag)
        return 1


def run_worker(spec: dict[str, Any], script_path: Path, output_dir: Path, run_dir: Path) -> tuple[dict[str, Any], int, float]:
    effective = dict(spec)
    effective["runtime"] = {"diag_path": str(run_dir / "worker-diagnostics.json")}
    effective_path = run_dir / "effective-requirements.json"
    json_dump(effective_path, effective)
    command = [sys.executable, str(Path(__file__).resolve()), "--worker", str(effective_path), str(script_path), str(output_dir)]
    (run_dir / "worker-command.json").write_text(json.dumps(command, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    started = time.monotonic()
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    timed_out = False
    try:
        stdout, stderr = process.communicate(timeout=float(spec.get("timeout_seconds") or DEFAULT_TIMEOUT))
    except subprocess.TimeoutExpired:
        timed_out = True
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        stdout, stderr = process.communicate()
    elapsed = time.monotonic() - started
    (run_dir / "worker-stdout.log").write_text(stdout or "", encoding="utf-8")
    (run_dir / "worker-stderr.log").write_text(stderr or "", encoding="utf-8")
    diag_path = run_dir / "worker-diagnostics.json"
    try:
        diag = json.loads(diag_path.read_text(encoding="utf-8"))
    except Exception:
        diag = {}
    diag["worker_exit_code"] = process.returncode
    diag["worker_elapsed_seconds"] = elapsed
    diag["worker_timed_out"] = timed_out
    diag["worker_command"] = command
    diag["worker_stdout_log"] = str(run_dir / "worker-stdout.log")
    diag["worker_stderr_log"] = str(run_dir / "worker-stderr.log")
    if timed_out:
        diag["error"] = f"worker timed out after {spec.get('timeout_seconds')} seconds"
    elif process.returncode != 0 and "error" not in diag:
        diag["error"] = f"worker exited with code {process.returncode}; see stderr log"
    return diag, process.returncode, elapsed


def inspect_tiff(path: Path) -> dict[str, Any]:
    from PIL import Image
    with Image.open(path) as check:
        check.verify()
    with Image.open(path) as image:
        image.load()
        tags = image.tag_v2
        compression_code = int(tags.get(259, 1))
        compression_names = {
            1: "none", 2: "ccitt_rle", 3: "ccitt_fax3", 4: "ccitt_fax4", 5: "lzw",
            6: "jpeg_old", 7: "jpeg", 8: "adobe_deflate", 32773: "packbits", 32946: "deflate",
        }
        x_resolution = tags.get(282)
        y_resolution = tags.get(283)
        def rational(value: Any) -> float | None:
            try:
                return float(value[0]) / float(value[1]) if isinstance(value, tuple) else float(value)
            except Exception:
                return None
        dpi = image.info.get("dpi")
        measured_dpi = [rational(x_resolution), rational(y_resolution)]
        if (measured_dpi[0] is None or measured_dpi[1] is None) and dpi:
            measured_dpi = [float(dpi[0]), float(dpi[1])]
        alpha_extrema = None
        if "A" in image.getbands():
            alpha_extrema = list(image.getchannel("A").getextrema())
        return {
            "format": image.format, "pixels": list(image.size), "mode": image.mode,
            "dpi": measured_dpi, "resolution_unit": int(tags.get(296, 2)),
            "compression_code": compression_code, "compression": compression_names.get(compression_code, f"code_{compression_code}"),
            "frames": int(getattr(image, "n_frames", 1)), "icc_profile_present": bool(image.info.get("icc_profile")),
            "alpha_extrema": alpha_extrema, "integrity": "Pillow verify() and full pixel decode succeeded",
        }


def _pdf_colorspace_name(value: Any) -> str:
    try:
        value = value.get_object()
    except Exception:
        pass
    if isinstance(value, list) and value:
        return str(value[0])
    return str(value) if value is not None else "unknown"


def inspect_pdf(path: Path) -> dict[str, Any]:
    from pypdf import PdfReader
    from pypdf.generic import ContentStream
    reader = PdfReader(str(path), strict=True)
    if len(reader.pages) != 1:
        raise ValueError(f"expected a single-page figure, found {len(reader.pages)} pages")
    page = reader.pages[0]
    box = page.mediabox
    width_pt = float(box.width)
    height_pt = float(box.height)
    operations: list[str] = []
    contents = page.get_contents()
    if contents is not None:
        stream = ContentStream(contents, reader)
        operations = [operator.decode("latin1") for _operands, operator in stream.operations]
    content_filters: list[str] = []
    try:
        raw_contents = page["/Contents"].get_object()
        raw_streams = list(raw_contents) if isinstance(raw_contents, list) else [raw_contents]
        for raw_stream in raw_streams:
            obj = raw_stream.get_object()
            filter_value = obj.get("/Filter")
            if filter_value is None:
                content_filters.append("none")
            elif isinstance(filter_value, list):
                content_filters.extend(str(item) for item in filter_value)
            else:
                content_filters.append(str(filter_value))
    except Exception:
        content_filters = []
    path_ops = {"m", "l", "c", "v", "y", "h", "re", "S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"}
    text_ops = {"Tj", "TJ", "'", '"'}
    resources = page.get("/Resources", {})
    xobjects: dict[str, Any] = {}
    images: list[dict[str, Any]] = []
    fonts: list[str] = []
    transparency_states = 0
    if resources:
        resources = resources.get_object()
        xobjects = resources.get("/XObject", {}) or {}
        xobjects = xobjects.get_object()
        for name, reference in xobjects.items():
            obj = reference.get_object()
            if obj.get("/Subtype") == "/Image":
                images.append({
                    "name": str(name), "pixels": [int(obj.get("/Width", 0)), int(obj.get("/Height", 0))],
                    "bits_per_component": int(obj.get("/BitsPerComponent", 0)) if obj.get("/BitsPerComponent") is not None else None,
                    "color_space": _pdf_colorspace_name(obj.get("/ColorSpace")),
                    "filter": str(obj.get("/Filter")), "smask": obj.get("/SMask") is not None,
                })
        font_resources = (resources.get("/Font", {}) or {}).get_object()
        for name, reference in font_resources.items():
            obj = reference.get_object()
            fonts.append(str(obj.get("/BaseFont", name)))
        ext_gstates = (resources.get("/ExtGState", {}) or {}).get_object()
        for _name, reference in ext_gstates.items():
            obj = reference.get_object()
            try:
                if float(obj.get("/ca", 1)) < 1 or float(obj.get("/CA", 1)) < 1:
                    transparency_states += 1
            except Exception:
                transparency_states += 1
    color_operators = sorted(set(operations).intersection({"rg", "RG", "g", "G", "k", "K", "sc", "SC", "scn", "SCN"}))
    return {
        "pages": len(reader.pages), "page_points": [width_pt, height_pt],
        "physical_inches": [width_pt / 72.0, height_pt / 72.0],
        "content_stream_filters": content_filters,
        "path_operator_count": sum(op in path_ops for op in operations),
        "text_operator_count": sum(op in text_ops for op in operations),
        "image_draw_count": sum(op == "Do" for op in operations),
        "images": images, "font_resource_names": fonts,
        "transparency_states": transparency_states,
        "transparency_present": transparency_states > 0 or any(image.get("smask") for image in images),
        "color_operators": color_operators,
        "color_spaces": sorted({image["color_space"] for image in images}),
        "integrity": "pypdf strict parse and content-stream decode succeeded",
    }


def inspect_pdf_fonts(path: Path) -> dict[str, Any]:
    executable = shutil.which("pdffonts")
    if not executable:
        return {"available": False, "reason": "pdffonts not found on PATH", "fonts": None}
    process = subprocess.run([executable, str(path)], capture_output=True, text=True, timeout=60)
    if process.returncode != 0:
        return {"available": True, "success": False, "reason": process.stderr.strip(), "fonts": None}
    lines = process.stdout.splitlines()
    fonts: list[dict[str, Any]] = []
    for line in lines[2:]:
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) < 8:
            continue
        yes_no = [index for index, part in enumerate(parts) if part in {"yes", "no"}]
        if len(yes_no) < 3:
            continue
        emb, sub, uni = yes_no[:3]
        name = parts[0]
        font_type = " ".join(parts[1:emb])
        fonts.append({"name": name, "type": font_type, "embedded": parts[emb] == "yes",
                      "subset": parts[sub] == "yes", "unicode": parts[uni] == "yes"})
    return {"available": True, "success": True, "fonts": fonts, "command": [executable, str(path)], "raw_output": process.stdout}


def inspect_eps(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    text = data.decode("latin1", errors="replace")
    header = text[:4096]
    bounding = re.search(r"(?m)^%%BoundingBox:\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)", header)
    hires = re.search(r"(?m)^%%HiResBoundingBox:\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)", header)
    match = hires or bounding
    box = [float(match.group(index)) for index in range(1, 5)] if match else None
    image_matches: list[dict[str, Any]] = []
    for candidate in re.finditer(r"(?m)^\s*(\d+)\s+(\d+)\s+(\d+)\s+\[[^\]]+\]", text):
        following = text[candidate.end():candidate.end() + 500]
        if re.search(r"\b(?:colorimage|image)\b", following):
            image_matches.append({"pixels": [int(candidate.group(1)), int(candidate.group(2))],
                                  "bits_per_component": int(candidate.group(3))})
    vector_count = len(re.findall(r"(?m)^\s*(?:[-+0-9.eE]+\s+){1,8}(?:m|l|c|v|y|re)\s*$", text))
    vector_count += len(re.findall(r"(?m)^\s*(?:S|s|f|F|f\*|B|B\*|b|b\*)\s*$", text))
    text_count = len(re.findall(r"\b(?:show|glyphshow|ashow|widthshow|awidthshow|kshow)\b", text))
    font_types = [int(item) for item in re.findall(r"/FontType\s+(\d+)\s+def\b", text)]
    font_names = sorted(set(re.findall(r"/FontName\s*/([^\s/]+)\s+def\b", text)))
    embedded = bool(font_types) and (bool(re.search(r"\b(?:sfnts|eexec|CharProcs)\b", text)) or 3 in font_types)
    color_ops = {name: len(re.findall(rf"\b{name}\b", text)) for name in ("setrgbcolor", "setcmykcolor", "setgray")}
    return {
        "eps_header": header.startswith("%!PS-Adobe") and "EPSF-" in header,
        "bounding_box_points": box,
        "physical_inches": [(box[2] - box[0]) / 72.0, (box[3] - box[1]) / 72.0] if box else None,
        "hires_bounding_box": hires is not None, "images": image_matches,
        "path_operator_count": vector_count, "text_operator_count": text_count,
        "font_types": font_types, "font_names": font_names, "fonts_embedded": embedded,
        "color_operators": color_ops,
        "transparency_present": False,
        "integrity": "EPS header and PostScript resources decoded; rendering checked separately",
    }


def render_artifact(path: Path, fmt: str, preview_base: Path) -> dict[str, Any]:
    from PIL import Image
    preview_base.parent.mkdir(parents=True, exist_ok=True)
    preview = preview_base.with_suffix(".png")
    result: dict[str, Any] = {"preview_path": str(preview), "renderer": None}
    try:
        if fmt == "tiff":
            with Image.open(path) as source:
                source.load()
                if source.mode in {"RGBA", "LA"}:
                    rgba = source.convert("RGBA")
                    background = Image.new("RGBA", rgba.size, "white")
                    background.alpha_composite(rgba)
                    rendered = background.convert("RGB")
                else:
                    rendered = source.convert("RGB")
                rendered.save(preview, format="PNG")
            result.update({"renderer": "Pillow full TIFF decode", "returncode": 0})
        elif fmt == "pdf":
            executable = shutil.which("pdftoppm")
            if not executable:
                return {**result, "success": False, "reason": "pdftoppm not found on PATH", "preview_path": None}
            command = [executable, "-f", "1", "-singlefile", "-r", "144", "-png", str(path), str(preview_base)]
            process = subprocess.run(command, capture_output=True, text=True, timeout=90)
            result.update({"renderer": "pdftoppm", "command": command, "returncode": process.returncode,
                           "stderr": process.stderr[-4000:]})
            if process.returncode != 0:
                return {**result, "success": False, "preview_path": None}
        elif fmt == "eps":
            executable = shutil.which("gs")
            if not executable:
                return {**result, "success": False, "reason": "Ghostscript (gs) not found on PATH", "preview_path": None}
            command = [executable, "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dEPSCrop", "-sDEVICE=pngalpha",
                       "-r144", f"-sOutputFile={preview}", str(path)]
            process = subprocess.run(command, capture_output=True, text=True, timeout=90)
            result.update({"renderer": "Ghostscript", "version": _tool_version(executable), "command": command,
                           "returncode": process.returncode, "stderr": process.stderr[-4000:]})
            if process.returncode != 0:
                return {**result, "success": False, "preview_path": None}
        else:
            return {**result, "success": False, "reason": f"no renderer for format {fmt}", "preview_path": None}
        with Image.open(preview) as image:
            image.load()
            rgb = image.convert("RGB")
            extrema = rgb.getextrema()
            blank = all(low == high for low, high in extrema)
            result.update({"success": not blank, "preview_pixels": list(image.size), "rgb_extrema": extrema,
                           "blank": blank, "reason": "render is uniform/blank" if blank else "render decoded successfully"})
            if blank:
                result["preview_path"] = str(preview)
        return result
    except Exception as exc:
        return {**result, "success": False, "reason": f"{type(exc).__name__}: {exc}"}


def _tool_version(executable: str) -> str | None:
    try:
        process = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=15)
        return (process.stdout or process.stderr).strip().splitlines()[0]
    except Exception:
        return None


def _check(checks: dict[str, Any], name: str, required: Any, measured: Any, passed: Any,
           reason: str | None = None, tool: str | None = None) -> None:
    item = {"required": required, "measured": measured, "pass": passed is True}
    if reason:
        item["reason"] = reason
    if tool:
        item["tool"] = tool
    checks[name] = item


def _close_enough(actual: float, expected: float, tolerance: float) -> bool:
    return math.isfinite(actual) and abs(actual - expected) <= tolerance


def compare_line_widths(widths: list[float] | None, requirement: dict[str, Any]) -> bool:
    if not widths:
        return False
    exact = requirement.get("exact_pt")
    minimum = requirement.get("min_pt")
    maximum = requirement.get("max_pt")
    if exact is not None and not all(_close_enough(width, exact, 0.01) for width in widths):
        return False
    if minimum is not None and min(widths) < minimum - 0.01:
        return False
    if maximum is not None and max(widths) > maximum + 0.01:
        return False
    return exact is not None or minimum is not None or maximum is not None


def schema_default(schema: dict[str, Any]) -> Any:
    if "const" in schema:
        return schema["const"]
    if "default" in schema:
        return schema["default"]
    types = schema.get("type")
    if isinstance(types, list):
        types = next((item for item in types if item != "null"), "null")
    return {"string": "", "integer": 0, "number": 0.0, "boolean": False, "array": [], "object": {}, "null": None}.get(types, None)


def _adapt_string_array(items: list[str], schema: dict[str, Any]) -> list[Any]:
    item_schema = schema.get("items", {}) if isinstance(schema, dict) else {}
    if item_schema.get("type") == "object":
        properties = item_schema.get("properties", {})
        return [{key: value for key, value in {"path": item, "source": item, "description": item}.items()
                 if not properties or key in properties} for item in items]
    return items


def build_result(config: dict[str, Any], spec: dict[str, Any], preflight: dict[str, Any], artifact: Path,
                 preflight_path: Path) -> tuple[dict[str, Any], list[str]]:
    contract = spec.get("output_contract")
    status = "complete" if preflight["all_pass"] else "failed"
    sources = [str(Path(preflight["inputs"]["requirements_path"]).resolve()),
               str(Path(preflight["inputs"]["script_path"]).resolve())]
    uncertainty = list(preflight.get("uncertainty", []))
    changes = list(preflight.get("change_records", []))
    errors = list(preflight.get("errors", []))
    defaults = {
        "case_id": spec.get("case_id"), "status": status, "artwork": str(artifact.resolve()),
        "artwork_path": str(artifact.resolve()), "figure": str(artifact.resolve()), "figure_path": str(artifact.resolve()),
        "output_file": str(artifact.resolve()), "output_path": str(artifact.resolve()), "file": str(artifact.resolve()),
        "file_path": str(artifact.resolve()), "preflight": str(preflight_path.resolve()), "preflight_path": str(preflight_path.resolve()),
        "sources": sources, "uncertainty": uncertainty, "change_records": changes, "errors": errors,
        "error": "; ".join(errors) if errors else None, "file_name": artifact.name, "format": spec.get("format"),
        "sha256": preflight.get("artifact", {}).get("sha256"), "bytes": preflight.get("artifact", {}).get("bytes"),
        "all_pass": preflight["all_pass"], "success": preflight["all_pass"], "completed": preflight["all_pass"],
    }
    if contract is None:
        return {key: defaults[key] for key in ("case_id", "status", "artwork", "preflight", "sources", "uncertainty", "change_records")}, []
    schema = contract
    if isinstance(contract, dict) and isinstance(contract.get("schema"), dict):
        schema = contract["schema"]
    if isinstance(schema, list):
        schema = {"type": "object", "required": schema, "additionalProperties": False}
    if not isinstance(schema, dict):
        return {"case_id": spec.get("case_id"), "status": status}, ["output_contract is not a recognized object schema"]
    if "result" in schema and isinstance(schema["result"], dict) and "properties" not in schema:
        schema = schema["result"]
    properties = schema.get("properties")
    if properties is None and isinstance(schema.get("fields"), dict):
        properties = schema["fields"]
    required_fields = list(schema.get("required", [])) if isinstance(schema.get("required"), list) else []
    if properties is None:
        properties = {key: {} for key in required_fields}
    fields = list(properties.keys())
    for field in required_fields:
        if field not in fields:
            fields.append(field)
    result: dict[str, Any] = {}
    contract_errors: list[str] = []

    def value_for(field: str, field_schema: dict[str, Any]) -> Any:
        key = norm_key(field)
        if key in defaults:
            value = defaults[key]
        elif key in {"artifacts", "outputs", "files"}:
            if field_schema.get("type") == "array":
                return _adapt_string_array([str(artifact.resolve()), str(preflight_path.resolve())], field_schema)
            nested_properties = field_schema.get("properties", {})
            values = {"artwork": str(artifact.resolve()), "figure": str(artifact.resolve()), "file": str(artifact.resolve()),
                      "preflight": str(preflight_path.resolve()), "preflight_path": str(preflight_path.resolve())}
            if nested_properties:
                return {name: value_for(name, subschema) for name, subschema in nested_properties.items()}
            return values
        elif key in {"message", "summary", "notes"}:
            value = "Artwork exported and preflighted from the final file." if preflight["all_pass"] else "; ".join(errors) or "Preflight failed."
        else:
            contract_errors.append(f"no evidence-backed mapping for output_contract field {field!r}")
            return schema_default(field_schema)
        if key == "case_id" and "const" in field_schema and value != field_schema["const"]:
            contract_errors.append(f"case_id {value!r} does not match output_contract const {field_schema['const']!r}")
        if key == "status" and isinstance(field_schema.get("enum"), list):
            enum = field_schema["enum"]
            if value not in enum:
                if preflight["all_pass"]:
                    value = next((item for item in enum if str(item).lower() in {"complete", "completed", "success", "passed", "ok"}), value)
                else:
                    value = next((item for item in enum if str(item).lower() in {"failed", "failure", "incomplete", "error"}), value)
        if isinstance(value, list) and field_schema.get("type") == "array":
            return _adapt_string_array([str(item) if not isinstance(item, (dict, list)) else json.dumps(item, ensure_ascii=False) for item in value], field_schema)
        expected_type = field_schema.get("type")
        if expected_type == "string" and value is not None and not isinstance(value, str):
            return json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)
        if expected_type == "object" and key == "preflight":
            return preflight
        return value

    for field in fields:
        field_schema = properties.get(field, {})
        if not isinstance(field_schema, dict):
            field_schema = {"type": str(field_schema)}
        result[field] = value_for(field, field_schema)
    if schema.get("additionalProperties") is not False:
        for field in ("case_id", "status"):
            if field not in result and field in required_fields:
                result[field] = defaults[field]
    if spec.get("case_id") is not None and "case_id" in result and result["case_id"] != spec.get("case_id"):
        contract_errors.append("result case_id differs from the input case_id")
    return result, contract_errors


def minimal_failure(output_dir: Path, message: str, case_id: Any = None) -> None:
    checks: dict[str, Any] = {}
    _check(checks, "configuration", "readable JSON configuration", None, False, message)
    _check(checks, "export", "successful make_figure import and export", None, False, message)
    preflight = {"schema_version": SCHEMA_VERSION, "case_id": case_id, "status": "failed", "all_pass": False,
                 "checks": checks, "errors": [message], "uncertainty": [message], "visual_review": {"status": "not_performed"}}
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        json_dump(output_dir / "preflight.json", preflight)
        json_dump(output_dir / "result.json", {"case_id": case_id, "status": "failed", "artwork": None,
                                               "preflight": str((output_dir / "preflight.json").resolve()),
                                               "sources": [], "uncertainty": [message], "change_records": []})
    except Exception as exc:
        print(f"cannot write failure reports: {type(exc).__name__}: {exc}", file=sys.stderr)


def parent_main(requirements_path: Path, script_path: Path, output_dir: Path, verify_existing: bool = False) -> int:
    output_dir.mkdir(parents=True, exist_ok=True)
    started = utc_now()
    run_id = f"{int(time.time())}-{uuid.uuid4().hex[:12]}"
    if os.environ.get("ARTWORK_WORK_ROOT"):
        work_root = Path(os.environ["ARTWORK_WORK_ROOT"]).expanduser().resolve()
    elif output_dir.resolve() == Path("/app/output") or Path("/app").exists():
        work_root = Path("/app/work")
    else:
        work_root = output_dir.resolve().parent / ".artwork-work"
    run_dir = work_root / f"artwork-{run_id}"
    run_dir.mkdir(parents=True, exist_ok=False)
    try:
        config = json.loads(requirements_path.read_text(encoding="utf-8"))
        if not isinstance(config, dict):
            raise TypeError("requirements JSON root must be an object")
    except Exception as exc:
        minimal_failure(output_dir, f"cannot read requirements: {type(exc).__name__}: {exc}")
        return 2
    spec = parse_requirements(config)
    case_id = spec.get("case_id")
    artifact = output_dir / str(spec.get("file_name")) if spec.get("file_name") else output_dir / "INVALID_FILE_NAME"
    preflight_path = output_dir / "preflight.json"
    result_path = output_dir / "result.json"
    previous = run_dir / "previous"
    moved_previous: dict[str, str] = {}
    quarantine_artifacts = [] if verify_existing else ([artifact] if spec.get("file_name") else [])
    for old in quarantine_artifacts + ([] if verify_existing else [preflight_path, result_path]):
        if old.exists() or old.is_symlink():
            previous.mkdir(parents=True, exist_ok=True)
            destination = previous / old.name
            shutil.move(str(old), str(destination))
            moved_previous[str(old)] = str(destination)
    if verify_existing:
        for old in (preflight_path, result_path):
            if old.exists():
                previous.mkdir(parents=True, exist_ok=True)
                shutil.move(str(old), str(previous / old.name))

    diag: dict[str, Any] = {}
    worker_exit = 0
    elapsed = 0.0
    if not verify_existing and spec.get("file_name") and spec.get("format") and not spec.get("errors"):
        diag, worker_exit, elapsed = run_worker(spec, script_path, output_dir, run_dir)
    elif verify_existing:
        diag = {"success": True, "verification_only": True}
    else:
        diag = {"success": False, "error": "; ".join(spec.get("errors") or ["missing file_name or format"])}

    checks: dict[str, Any] = {}
    errors: list[str] = list(spec.get("errors", []))
    uncertainty: list[str] = []
    fmt = spec.get("format")
    artifact_exists = artifact.is_file() if spec.get("file_name") else False
    detected = detect_format(artifact) if artifact_exists else None
    inspection: dict[str, Any] = {}
    inspection_error = None
    if artifact_exists and detected == "tiff":
        try:
            inspection = inspect_tiff(artifact)
        except Exception as exc:
            inspection_error = f"{type(exc).__name__}: {exc}"
    elif artifact_exists and detected == "pdf":
        try:
            inspection = inspect_pdf(artifact)
        except Exception as exc:
            inspection_error = f"{type(exc).__name__}: {exc}"
    elif artifact_exists and detected == "eps":
        try:
            inspection = inspect_eps(artifact)
        except Exception as exc:
            inspection_error = f"{type(exc).__name__}: {exc}"
    elif artifact_exists:
        inspection_error = "content signature does not match TIFF, PDF, or EPS"

    worker_ok = bool(diag.get("success")) and worker_exit == 0 and artifact_exists
    if verify_existing:
        worker_ok = artifact_exists
    export_reason = diag.get("error") or inspection_error
    _check(checks, "export", "make_figure() imported in a child process and export completed" if not verify_existing else "existing artifact available for verification",
           {"success": bool(diag.get("success")), "exit_code": worker_exit, "elapsed_seconds": elapsed,
            "error": diag.get("error"), "timed_out": diag.get("worker_timed_out", False)}, worker_ok,
           export_reason, "child Python process" if not verify_existing else "filesystem")
    _check(checks, "file_name", spec.get("file_name"), artifact.name if artifact_exists else None,
           artifact_exists and artifact.name == spec.get("file_name"), None if artifact_exists else "required artifact is absent")
    _check(checks, "file_format", fmt, detected, artifact_exists and detected == fmt and not inspection_error,
           inspection_error, "file signature plus format parser")
    _check(checks, "file_readable", "nonempty, decodable TIFF/PDF/EPS", inspection.get("integrity") if inspection else None,
           bool(inspection) and not inspection_error, inspection_error)
    if inspection_error:
        errors.append(inspection_error)
    detected_inspection = inspection
    if detected != fmt:
        inspection = {}

    current_hash = sha256_file(artifact) if artifact_exists else None
    if current_hash and diag.get("artifact_sha256") and current_hash != diag["artifact_sha256"]:
        errors.append("artifact changed after the worker measured it")
    diag_matches = bool(current_hash and diag.get("artifact_sha256") == current_hash)

    if fmt == "tiff":
        pixels = inspection.get("pixels")
        target = diag.get("target_pixels")
        if not target and spec.get("width_in") and spec.get("height_in") and spec.get("dpi"):
            target = [round(spec["width_in"] * spec["dpi"]), round(spec["height_in"] * spec["dpi"])]
        required_pixels: Any = target or "positive integer pixel dimensions"
        pixels_pass = bool(pixels) and ((pixels == target) if target else all(int(value) > 0 for value in pixels))
        _check(checks, "pixel_size", required_pixels, pixels, pixels_pass, tool="Pillow")
        if spec.get("dpi") is not None:
            measured_dpi = inspection.get("dpi")
            dpi_pass = bool(measured_dpi) and all(_close_enough(float(value), float(spec["dpi"]), 0.05) for value in measured_dpi[:2])
            _check(checks, "resolution_dpi", spec["dpi"], measured_dpi, dpi_pass, tool="TIFF XResolution/YResolution tags")
        if spec.get("width_in") and spec.get("height_in"):
            physical = None
            if pixels and inspection.get("dpi") and all(inspection["dpi"][:2]):
                physical = [pixels[0] / inspection["dpi"][0], pixels[1] / inspection["dpi"][1]]
            tolerance = [0.51 / spec["dpi"], 0.51 / spec["dpi"]] if spec.get("dpi") else [0.001, 0.001]
            size_pass = bool(physical) and _close_enough(physical[0], spec["width_in"], tolerance[0]) and _close_enough(physical[1], spec["height_in"], tolerance[1])
            _check(checks, "physical_size_inches", [spec["width_in"], spec["height_in"]], physical, size_pass,
                   f"raster quantization tolerance +/-0.51 output pixel per axis; measured from pixels/DPI", "Pillow + TIFF tags")
        if spec.get("color_mode") is not None:
            _check(checks, "color_mode", spec["color_mode"], inspection.get("mode"), inspection.get("mode") == spec["color_mode"], tool="Pillow")
        else:
            _check(checks, "color_mode_inspection", "read actual TIFF mode without assuming it from save parameters",
                   inspection.get("mode"), inspection.get("mode") is not None, tool="Pillow")
        if spec.get("compression") is not None:
            expected_compression = {
                "raw": "none", "tiff_lzw": "lzw", "tiff_adobe_deflate": "adobe_deflate",
                "tiff_deflate": "deflate", "packbits": "packbits", "jpeg": "jpeg",
            }.get(spec["compression"], "unknown")
            _check(checks, "compression", spec["compression"], {"code": inspection.get("compression_code"), "name": inspection.get("compression")},
                   inspection.get("compression") == expected_compression, tool="TIFF tag 259")
        if spec.get("transparent") is not None:
            if spec["transparent"]:
                alpha = inspection.get("alpha_extrema")
                transparent_pass = inspection.get("mode") == "RGBA" and bool(alpha) and alpha[0] < 255
                measured = {"mode": inspection.get("mode"), "alpha_extrema": alpha}
            else:
                alpha = inspection.get("alpha_extrema")
                transparent_pass = alpha is None or alpha[0] == 255
                measured = {"mode": inspection.get("mode"), "alpha_extrema": alpha, "policy": "opaque/flattened"}
            _check(checks, "transparency", "preserve alpha" if spec["transparent"] else "opaque or flattened", measured, transparent_pass, tool="Pillow pixel read")
    elif fmt in {"pdf", "eps"}:
        physical = inspection.get("physical_inches")
        if spec.get("width_in") and spec.get("height_in"):
            size_pass = bool(physical) and _close_enough(physical[0], spec["width_in"], 0.02) and _close_enough(physical[1], spec["height_in"], 0.02)
            _check(checks, "physical_size_inches", [spec["width_in"], spec["height_in"]], physical, size_pass,
                   "page/bounding-box comparison tolerance 0.02 inch", "pypdf MediaBox" if fmt == "pdf" else "EPS HiResBoundingBox/BoundingBox")
        else:
            _check(checks, "page_geometry_inspection", "read actual vector page geometry", physical, physical is not None)
        if spec.get("dpi") is not None:
            _check(checks, "raster_element_dpi", spec["dpi"],
                   {"canvas": "vector; output DPI is not a canvas pixel density", "embedded_source_images": diag.get("images") if diag_matches else None},
                   diag_matches, "DPI applies to rasterized elements, not vector page dimensions")
        if spec.get("color_mode") is not None:
            required_mode = spec["color_mode"]
            if fmt == "pdf":
                operators = inspection.get("color_operators") or []
                spaces = inspection.get("color_spaces") or []
                if required_mode == "RGB":
                    color_pass = any(op in operators for op in ("rg", "RG")) or any("RGB" in space for space in spaces)
                elif required_mode == "CMYK":
                    color_pass = any(op in operators for op in ("k", "K")) or any("CMYK" in space for space in spaces)
                elif required_mode == "L":
                    color_pass = any(op in operators for op in ("g", "G")) or any("Gray" in space for space in spaces)
                else:
                    color_pass = False
                measured = {"operators": operators, "image_color_spaces": spaces}
            else:
                operators = inspection.get("color_operators") or {}
                expected_ops = {"RGB": "setrgbcolor", "CMYK": "setcmykcolor", "L": "setgray"}.get(required_mode)
                color_pass = bool(expected_ops and operators.get(expected_ops, 0) > 0)
                measured = operators
            _check(checks, "color_mode", required_mode, measured, color_pass,
                   "content operators and embedded-image color spaces; no ICC-based color-management guarantee")
        if spec.get("compression") is not None:
            if fmt == "pdf":
                filters = inspection.get("content_stream_filters")
                compression_pass = bool(filters)
                if filters:
                    compression_pass = all(item == "none" for item in filters) if spec["compression"] == 0 else all(item == "/FlateDecode" for item in filters)
                _check(checks, "compression", spec["compression"], {"content_stream_filters": filters}, compression_pass,
                       "FlateDecode presence is measured; a numeric Matplotlib compression level is not retained in the file and is not independently claimed",
                       "pypdf page content stream dictionaries")
            else:
                _check(checks, "compression", spec["compression"], "none" if spec["compression"] == "none" else None,
                       spec["compression"] == "none", "EPS compression other than none is unsupported")
        if spec.get("transparent") is not None:
            if fmt == "eps" and spec["transparent"]:
                transparency_pass = False
                transparency_reason = "EPS cannot preserve alpha transparency; PDF was not substituted"
            elif spec["transparent"]:
                transparency_pass = bool(inspection.get("transparency_present"))
                transparency_reason = None if transparency_pass else "no ExtGState alpha or image SMask detected"
            else:
                flattening = diag.get("transparency_flattening") if diag_matches else None
                transparency_pass = bool(flattening and flattening.get("success"))
                if fmt == "pdf":
                    transparency_pass = transparency_pass and not inspection.get("transparency_present")
                transparency_reason = None if transparency_pass else "verified artist-alpha compositing over the declared background is unavailable or incomplete"
            _check(checks, "transparency", "preserve alpha" if spec["transparent"] else "composite alpha over the declared background; no live transparency",
                   {"present": inspection.get("transparency_present"), "ext_gstate_count": inspection.get("transparency_states"),
                    "flattening": diag.get("transparency_flattening") if diag_matches else None,
                    "format_capability": "none" if fmt == "eps" else "PDF alpha/ExtGState/SMask"},
                   transparency_pass, transparency_reason)

    if spec.get("line_width") is not None:
        widths = diag.get("line_widths_pt") if diag_matches else None
        _check(checks, "line_width", spec["line_width"],
               {"widths_pt": widths, "records": diag.get("line_width_records") if diag_matches else None},
               compare_line_widths(widths, spec["line_width"]),
               None if diag_matches else "current-run Figure diagnostics tied to the final SHA-256 are unavailable",
               "matplotlib Figure artists")
    if spec.get("file_size") is not None:
        actual_bytes = artifact.stat().st_size if artifact_exists else None
        bounds = spec["file_size"]
        size_ok = actual_bytes is not None
        if actual_bytes is not None:
            if bounds.get("max_bytes") is not None:
                size_ok = size_ok and actual_bytes <= bounds["max_bytes"]
            if bounds.get("min_bytes") is not None:
                size_ok = size_ok and actual_bytes >= bounds["min_bytes"]
            if bounds.get("exact_bytes") is not None:
                size_ok = size_ok and actual_bytes == bounds["exact_bytes"]
        _check(checks, "file_size_bytes", bounds, actual_bytes, size_ok, tool="os.stat on final artifact")

    if fmt in {"pdf", "eps"}:
        if fmt == "pdf":
            font_info = inspect_pdf_fonts(artifact) if detected == "pdf" and not inspection_error else {"available": False, "fonts": None, "reason": inspection_error}
            fonts = font_info.get("fonts")
            font_measure: Any = {"fonts": fonts, "tool_available": font_info.get("available"), "reason": font_info.get("reason")}
            fonts_measured = fonts is not None
            if spec.get("embed_fonts") is not None:
                embedded_pass = fonts_measured and (all(font["embedded"] for font in fonts) if spec["embed_fonts"] else True)
                _check(checks, "font_embedding", spec["embed_fonts"], font_measure, embedded_pass,
                       font_info.get("reason") or ("no font resources found" if fonts == [] and spec["embed_fonts"] else None), "pdffonts")
            else:
                _check(checks, "font_inspection", "enumerate actual PDF fonts and embedding flags", font_measure, fonts_measured,
                       font_info.get("reason"), "pdffonts")
            if spec.get("font_type") is not None:
                requested_type = spec["font_type"]
                type_pass = fonts_measured and bool(fonts) and all(
                    ("truetype" in font["type"].lower()) if requested_type == 42 else ("type 3" in font["type"].lower())
                    for font in fonts
                )
                _check(checks, "font_type", requested_type, fonts, type_pass,
                       "Type 42 is verified as TrueType/CID TrueType outlines in the PDF; CFF Type 0C is not accepted as Type 42", "pdffonts")
        else:
            fonts_measured = bool(inspection) and not inspection_error
            embedded = inspection.get("fonts_embedded")
            font_measure = {"names": inspection.get("font_names"), "types": inspection.get("font_types"), "embedded": embedded}
            if spec.get("embed_fonts") is not None:
                embedded_pass = fonts_measured and (bool(embedded) and bool(inspection.get("font_types")) if spec["embed_fonts"] else True)
                _check(checks, "font_embedding", spec["embed_fonts"], font_measure, embedded_pass,
                       "direct EPS resource inspection; Ghostscript rendering is separate")
            else:
                _check(checks, "font_inspection", "inspect EPS font resources", font_measure, fonts_measured)
            if spec.get("font_type") is not None:
                types = inspection.get("font_types") or []
                _check(checks, "font_type", spec["font_type"], types, bool(types) and all(item == spec["font_type"] for item in types))

        native_count = diag.get("native_image_count") if diag_matches else None
        file_image_count = len(inspection.get("images") or [])
        path_count = inspection.get("path_operator_count")
        source_vectors = diag.get("vector_artist_count") if diag_matches else None
        vector_required = spec.get("vector") is True or (source_vectors is not None and source_vectors > 0)
        unexpected_images = file_image_count - native_count if native_count is not None else None
        measurements_available = bool(inspection) and path_count is not None and inspection.get("images") is not None
        vector_pass = measurements_available and (not vector_required or (
            bool(path_count and path_count > 0) and unexpected_images is not None and unexpected_images <= 0
        ))
        _check(checks, "vector_preservation", bool(vector_required),
               {"source_vector_artists": source_vectors, "native_source_images": native_count,
                "file_images": inspection.get("images"), "unexpected_image_count": unexpected_images,
                "path_operator_count": path_count, "text_operator_count": inspection.get("text_operator_count")},
               vector_pass, "native bitmaps are allowed; additional raster images or absent vector paths fail a vector requirement")

    if spec.get("font_family") is not None:
        fonts = diag.get("fonts") if diag_matches else None
        family_pass = bool(fonts) and all(not font.get("fallback", True) for font in fonts)
        if spec.get("allow_font_substitution"):
            family_pass = bool(fonts)
        _check(checks, "font_family", spec["font_family"], fonts, family_pass,
               "fallback disclosure" if fonts else "current-run font diagnostics unavailable", "matplotlib font_manager")
    if spec.get("font_size_pt") is not None:
        fonts = diag.get("fonts") if diag_matches else None
        sizes = sorted({font.get("size_pt") for font in fonts or [] if font.get("size_pt") is not None})
        _check(checks, "font_size_pt", spec["font_size_pt"], sizes,
               bool(sizes) and all(_close_enough(size, spec["font_size_pt"], 0.01) for size in sizes))

    if spec.get("min_image_dpi") is not None:
        images = diag.get("images") if diag_matches else None
        effective = [value for image in images or [] for value in image.get("effective_dpi", []) if value is not None]
        image_pass = bool(images is not None) and (not effective or min(effective) >= spec["min_image_dpi"] - 0.05)
        _check(checks, "embedded_image_effective_dpi", {"minimum": spec["min_image_dpi"], "scope": "source pixels / placed size; no credit for resampling or DPI tags"},
               images, image_pass, "native embedded-image detail cannot be inferred from output DPI metadata")

    text_outside = diag.get("text_outside_canvas") if diag_matches else None
    _check(checks, "text_bounds", "all visible Text artist bounds inside the fixed canvas", text_outside,
           text_outside == [], None if text_outside is not None else "current-run Figure geometry unavailable")
    if diag_matches:
        all_warnings = list(diag.get("warnings") or [])
        glyph_warnings: Any = [item for item in all_warnings if re.search(r"(?i)glyph .* missing|missing from (?:current )?font|font family .* not found", item)]
        substitutions: Any = [font for font in diag.get("fonts", []) if font.get("fallback")]
        glyph_pass = not glyph_warnings and not substitutions
    else:
        glyph_warnings = None
        substitutions = None
        glyph_pass = False
    _check(checks, "glyph_and_font_warnings", "no missing-glyph or unintended font-substitution warnings",
           {"warnings": glyph_warnings, "fallback_fonts": substitutions}, glyph_pass,
           None if diag_matches else "current-run warnings and font diagnostics tied to the final SHA-256 are unavailable")

    preview = render_artifact(artifact, detected, run_dir / "render" / "preview") if artifact_exists and detected else {
        "success": False, "reason": "artifact absent or content format unrecognized", "preview_path": None}
    _check(checks, "actual_render", "final file rendered and preview decoded as nonblank",
           {key: value for key, value in preview.items() if key != "command"}, bool(preview.get("success")),
           preview.get("reason"), preview.get("renderer"))
    if not preview.get("success"):
        errors.append(f"render failed: {preview.get('reason') or 'unknown renderer failure'}")

    _check(checks, "unknown_requirements", [], spec.get("unknown"), not spec.get("unknown"),
           "unrecognized requirements are never silently ignored")
    uncertainty.extend(f"Unsupported or unrecognized requirement: {item}" for item in spec.get("unknown", []))
    uncertainty.extend(f"Export specification error: {item}" for item in spec.get("errors", []))
    if fmt == "tiff" and inspection:
        uncertainty.append("TIFF color mode and ICC-profile presence are measured; no ICC-based color-management fidelity is claimed.")
    if fmt in {"pdf", "eps"} and diag.get("images"):
        uncertainty.append("Vector page geometry/DPI and native embedded-image effective DPI are distinct measurements.")

    preflight: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "case_id": case_id, "run_id": run_id,
        "started_at": started, "ended_at": utc_now(), "status": "pending", "all_pass": False,
        "artifact": {"path": str(artifact.resolve()), "bytes": artifact.stat().st_size if artifact_exists else None,
                     "sha256": current_hash, "detected_format": detected},
        "inputs": {"requirements_path": str(requirements_path.resolve()), "script_path": str(script_path.resolve()),
                   "requirements_sha256": sha256_file(requirements_path), "script_sha256": sha256_file(script_path)},
        "environment": {"versions": _module_versions(), "backend": "Agg for Figure creation; format-specific Matplotlib writers",
                        "output_dir": str(output_dir.resolve()), "work_dir": str(run_dir.resolve()), "cwd": str(Path.cwd())},
        "checks": checks, "errors": errors, "uncertainty": list(dict.fromkeys(uncertainty)),
        "change_records": diag.get("changes", []) if isinstance(diag, dict) else [],
        "worker": {"diagnostics_path": str((run_dir / "worker-diagnostics.json").resolve()),
                   "stdout_log": str((run_dir / "worker-stdout.log").resolve()) if not verify_existing else None,
                   "stderr_log": str((run_dir / "worker-stderr.log").resolve()) if not verify_existing else None,
                   "timed_out": diag.get("worker_timed_out", False), "exit_code": worker_exit},
        "rendering": {**preview, "visual_review": {"status": "not_performed_by_script",
                      "required_action": "Agent must open the preview and inspect labels, glyphs, alpha, clipping, aspect ratio and artist alignment."}},
        "embedded_images": {"figure_source_measurements": diag.get("images") if diag_matches else None,
                            "file_image_objects": detected_inspection.get("images") if detected_inspection else None,
                            "native_detail_recovery_claimed": False},
        "previous_outputs_moved_to_work": moved_previous,
    }
    preflight["all_pass"] = all(item.get("pass") is True for item in checks.values())
    preflight["status"] = "complete" if preflight["all_pass"] else "failed"
    result, contract_errors = build_result(config, spec, preflight, artifact, preflight_path)
    _check(checks, "output_contract", "exact case_id and declared result fields; no undeclared keys when closed",
           {"declared_contract": spec.get("output_contract"), "result_fields": list(result), "errors": contract_errors},
           not contract_errors and (spec.get("case_id") is None or result.get("case_id", spec.get("case_id")) == spec.get("case_id")),
           "; ".join(contract_errors) if contract_errors else None)
    preflight["all_pass"] = all(item.get("pass") is True for item in checks.values())
    preflight["status"] = "complete" if preflight["all_pass"] else "failed"
    result, second_contract_errors = build_result(config, spec, preflight, artifact, preflight_path)
    if second_contract_errors:
        preflight["all_pass"] = False
        preflight["status"] = "failed"
    preflight["ended_at"] = utc_now()
    json_dump(preflight_path, preflight)
    json_dump(result_path, result)
    return 0 if preflight["all_pass"] else 2


def self_check() -> int:
    report = {"versions": _module_versions(), "tools": {name: shutil.which(name) for name in ("pdftoppm", "pdffonts", "pdfinfo", "gs")},
              "fixed_interface": "export_artwork.py <要求.json> <作图脚本.py> <输出目录>"}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not report["versions"]["matplotlib"].startswith("unavailable") and not report["versions"]["PIL"].startswith("unavailable") else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export and independently preflight a real matplotlib artwork file.",
                                     usage="export_artwork.py <要求.json> <作图脚本.py> <输出目录>")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--verify-existing", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--self-check", action="store_true", help="print dependency/tool availability and exit")
    parser.add_argument("requirements", nargs="?", metavar="要求.json")
    parser.add_argument("script", nargs="?", metavar="作图脚本.py")
    parser.add_argument("output_dir", nargs="?", metavar="输出目录")
    args = parser.parse_args(argv)
    if args.self_check:
        return self_check()
    if not args.requirements or not args.script or not args.output_dir:
        parser.error("the formal interface requires exactly three positional arguments")
    requirements_path = Path(args.requirements).expanduser().resolve()
    script_path = Path(args.script).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser().resolve()
    if args.worker:
        spec = json.loads(requirements_path.read_text(encoding="utf-8"))
        runtime = spec.pop("runtime", {})
        return worker_main(spec, script_path, output_dir, Path(runtime["diag_path"]))
    return parent_main(requirements_path, script_path, output_dir, verify_existing=args.verify_existing)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"export_artwork.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        traceback.print_exc()
        raise SystemExit(2)
