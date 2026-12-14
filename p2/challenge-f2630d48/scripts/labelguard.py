#!/usr/bin/env python3
"""Deterministic, review-gated scientific figure label editing.

Only Pillow, NumPy and fontTools are used for image/font operations.  The
program never invokes OCR, translates text, or treats its geometric checks as a
visual correctness proof.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from xml.sax.saxutils import escape as xml_escape, quoteattr

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont
from fontTools.ttLib import TTFont


SCHEMA_VERSION = "1.0"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".gif"}
PLACEHOLDERS = {
    "@case_id", "@output_image", "@label_audit", "@status", "@sources",
    "@uncertainty", "@change_records", "@editable_svg", "@preview_image",
}
VISUAL_CHECKS = (
    "target_text_and_language",
    "no_old_text_ghosting",
    "no_arrow_or_graphic_occlusion",
    "layout_readability",
    "non_target_visual_integrity",
)


class LabelGuardError(Exception):
    """An input, plan, or artifact error suitable for a concise CLI message."""


class DuplicateKeyError(LabelGuardError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def object_without_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKeyError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def reject_json_constant(value):
    raise LabelGuardError(f"non-finite JSON number is not allowed: {value}")


def load_json(path: Path):
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(
                handle,
                object_pairs_hook=object_without_duplicates,
                parse_constant=reject_json_constant,
            )
    except LabelGuardError:
        raise
    except FileNotFoundError as exc:
        raise LabelGuardError(f"JSON file not found: {path}") from exc
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise LabelGuardError(f"cannot read JSON {path}: {exc}") from exc


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    os.replace(temporary, path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_component(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("._")
    return cleaned[:80] or "label"


def diagnostic_text(value: str) -> str:
    """ASCII-escape ids in auxiliary images; audit/result retain the exact id."""
    return value.encode("unicode_escape").decode("ascii")


def resolved_under(base: Path, value: str, description: str) -> Path:
    if not isinstance(value, str) or not value:
        raise LabelGuardError(f"{description} must be a non-empty path string")
    base = base.resolve()
    candidate = Path(value)
    candidate = (candidate if candidate.is_absolute() else base / candidate).resolve()
    try:
        candidate.relative_to(base)
    except ValueError as exc:
        raise LabelGuardError(f"{description} escapes its allowed directory: {value}") from exc
    return candidate


def existing_path(value: str, bases: list[Path], description: str) -> Path:
    if not isinstance(value, str) or not value:
        raise LabelGuardError(f"{description} must be a non-empty path string")
    path = Path(value)
    candidates = [path] if path.is_absolute() else [base / path for base in bases]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise LabelGuardError(f"{description} not found: {value}")


def finite_number(value, description: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise LabelGuardError(f"{description} must be a finite number")
    return float(value)


def bbox(value, description: str) -> list[float]:
    if not isinstance(value, list) or len(value) != 4:
        raise LabelGuardError(f"{description} must be [x0,y0,x1,y1]")
    result = [finite_number(item, description) for item in value]
    if result[2] <= result[0] or result[3] <= result[1]:
        raise LabelGuardError(f"{description} has zero/negative area: {value}")
    return result


def int_bbox(value) -> list[int]:
    return [int(math.floor(value[0])), int(math.floor(value[1])),
            int(math.ceil(value[2])), int(math.ceil(value[3]))]


def clip_box(value, width: int, height: int):
    x0, y0, x1, y1 = int_bbox(value)
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(width, x1), min(height, y1)
    if x1 <= x0 or y1 <= y0:
        return None
    return [x0, y0, x1, y1]


def union_box(boxes):
    boxes = [item for item in boxes if item is not None]
    if not boxes:
        return None
    return [min(item[0] for item in boxes), min(item[1] for item in boxes),
            max(item[2] for item in boxes), max(item[3] for item in boxes)]


def expand_box(value, amount: float):
    return [value[0] - amount, value[1] - amount,
            value[2] + amount, value[3] + amount]


def intersection_area(a, b) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0.0, min(a[3], b[3]) - max(a[1], b[1]))


def box_distance(a, b) -> float:
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


def padding_values(value) -> list[float]:
    if value is None:
        return [0.0, 0.0, 0.0, 0.0]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = finite_number(value, "padding")
        if number < 0:
            raise LabelGuardError("padding cannot be negative")
        return [number] * 4
    if isinstance(value, list) and len(value) == 4:
        result = [finite_number(item, "padding") for item in value]
        if min(result) < 0:
            raise LabelGuardError("padding cannot be negative")
        return result  # top, right, bottom, left
    raise LabelGuardError("padding must be a non-negative number or [top,right,bottom,left]")


def rgba(value, description="color") -> tuple[int, int, int, int]:
    if isinstance(value, str):
        try:
            parsed = ImageColor.getrgb(value)
        except ValueError as exc:
            raise LabelGuardError(f"invalid {description}: {value}") from exc
        return parsed if len(parsed) == 4 else (*parsed, 255)
    if isinstance(value, list) and len(value) in (3, 4):
        if any(isinstance(item, bool) or not isinstance(item, int) or not 0 <= item <= 255 for item in value):
            raise LabelGuardError(f"{description} channels must be integers in 0..255")
        return tuple(value) if len(value) == 4 else (*value, 255)
    raise LabelGuardError(f"{description} must be a CSS color or RGB/RGBA integer list")


class Issues:
    def __init__(self):
        self.errors = []
        self.warnings = []
        self._seen = set()

    @staticmethod
    def _add(collection, seen, code, message, **context):
        item = {"code": code, "message": message, **context}
        key = json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
        if key not in seen:
            seen.add(key)
            collection.append(item)

    def error(self, code, message, **context):
        self._add(self.errors, self._seen, code, message, **context)

    def warning(self, code, message, **context):
        # A separate de-duplication namespace is unnecessary for normal use;
        # include the severity in the key to retain a warning and an error.
        key = ("warning", code, message, json.dumps(context, sort_keys=True, default=str))
        if key not in self._seen:
            self._seen.add(key)
            self.warnings.append({"code": code, "message": message, **context})


# ---------------------------------------------------------------------------
# Input inspection and output-contract handling
# ---------------------------------------------------------------------------


def read_case(input_dir: Path):
    case = load_json(input_dir / "case.json")
    if not isinstance(case, dict):
        raise LabelGuardError("case.json must contain a JSON object")
    case_id = case.get("case_id")
    if not isinstance(case_id, str) or not case_id:
        raise LabelGuardError("case.json case_id must be a non-empty string")
    return case, case_id


def known_placeholder(name: str):
    mapping = {
        "case_id": "@case_id",
        "output_image": "@output_image",
        "label_audit": "@label_audit",
        "status": "@status",
        "sources": "@sources",
        "uncertainty": "@uncertainty",
        "change_records": "@change_records",
        "editable_svg": "@editable_svg",
        "preview_image": "@preview_image",
    }
    return mapping.get(name)


def normalize_field_spec(spec):
    if isinstance(spec, str):
        aliases = {"path": "string", "file": "string", "image": "string", "str": "string",
                   "float": "number", "int": "integer", "bool": "boolean", "dict": "object"}
        return {"type": aliases.get(spec, spec)}
    if isinstance(spec, dict):
        return copy.deepcopy(spec)
    if spec is None:
        return {}
    return {}


def contract_fields(contract):
    """Return (field schemas, required names, closed, kind), or None if unknown."""
    if not isinstance(contract, dict):
        return None
    if isinstance(contract.get("properties"), dict):
        required = contract.get("required", [])
        required = set(required) if isinstance(required, list) else set()
        return ({key: normalize_field_spec(value) for key, value in contract["properties"].items()},
                required, contract.get("additionalProperties", True) is False, "json_schema")
    if "fields" in contract:
        fields = contract["fields"]
        schemas, required = {}, set()
        if isinstance(fields, dict):
            for name, raw in fields.items():
                schemas[name] = normalize_field_spec(raw)
                if not isinstance(raw, dict) or raw.get("required", True):
                    required.add(name)
            return schemas, required, contract.get("additionalProperties", False) is False, "fields_dict"
        if isinstance(fields, list):
            for entry in fields:
                if isinstance(entry, str):
                    name, raw = entry, {}
                elif isinstance(entry, dict) and isinstance(entry.get("name", entry.get("key")), str):
                    name = entry.get("name", entry.get("key"))
                    raw = {key: copy.deepcopy(value) for key, value in entry.items() if key not in ("name", "key")}
                else:
                    return None
                schemas[name] = normalize_field_spec(raw)
                if raw.get("required", True):
                    required.add(name)
            return schemas, required, contract.get("additionalProperties", False) is False, "fields_list"
        return None
    # A simple field mapping has no JSON-Schema/container keywords.
    if contract and not (set(contract) & {"type", "required", "$schema", "additionalProperties"}):
        if all(isinstance(key, str) and isinstance(value, (str, dict)) for key, value in contract.items()):
            schemas = {key: normalize_field_spec(value) for key, value in contract.items()}
            required = {key for key, value in contract.items()
                        if not isinstance(value, dict) or value.get("required", True)}
            return schemas, required, True, "field_mapping"
    return None


def template_for_fields(schemas, required):
    result = {}
    for name, schema in schemas.items():
        placeholder = known_placeholder(name)
        if placeholder:
            result[name] = placeholder
        elif "default" in schema:
            result[name] = copy.deepcopy(schema["default"])
        elif schema.get("type") == "object" and isinstance(schema.get("properties"), dict):
            nested_required = set(schema.get("required", []))
            result[name] = template_for_fields(
                {key: normalize_field_spec(value) for key, value in schema["properties"].items()},
                nested_required,
            )
        else:
            result[name] = None
    return result


def command_inspect(args) -> int:
    input_dir, work = Path(args.input_dir), Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    case_path = input_dir / "case.json"
    case = load_json(case_path)
    if not isinstance(case, dict):
        raise LabelGuardError("case.json must contain a JSON object")
    issues = Issues()
    case_id = case.get("case_id")
    if not isinstance(case_id, str) or not case_id:
        issues.error("invalid_case_id", "case_id must be a non-empty string; it was not inferred")
        case_id = None
    contract_present = "output_contract" in case
    contract = case.get("output_contract")
    fields = contract_fields(contract) if contract_present else None
    if not contract_present:
        issues.error("output_contract_missing", "output_contract is absent; no contract was invented")
    elif fields is None:
        issues.error("output_contract_unsupported", "output_contract was preserved but its shape is unsupported")
    task_path = input_dir / "task.md"
    task_record = {"path": "task.md", "present": task_path.is_file()}
    if task_path.is_file():
        task_record.update({"sha256": sha256_file(task_path), "bytes": task_path.stat().st_size})
    images = []
    for path in sorted((item for item in input_dir.rglob("*") if item.is_file()),
                       key=lambda item: item.relative_to(input_dir).as_posix()):
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        record = {
            "path": path.relative_to(input_dir).as_posix(),
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        }
        try:
            with Image.open(path) as image:
                record.update({"format": image.format, "mode": image.mode,
                               "width": image.width, "height": image.height})
        except Exception as exc:  # inspection records, rather than hides, bad images
            record["read_error"] = str(exc)
            issues.warning("image_read_error", f"{record['path']}: {exc}")
        images.append(record)
    inspection = {
        "schema_version": SCHEMA_VERSION,
        "created_at": utc_now(),
        "case_id": case_id,
        "case_json": {"path": "case.json", "sha256": sha256_file(case_path)},
        "task_md": task_record,
        "output_contract_present": contract_present,
        "output_contract": copy.deepcopy(contract) if contract_present else None,
        "images": images,
        "language_inference_performed": False,
        "translation_performed": False,
        "errors": issues.errors,
        "warnings": issues.warnings,
    }
    write_json(work / "input-inspection.json", inspection)
    if fields:
        schemas, required, _closed, _kind = fields
        template = template_for_fields(schemas, required)
    else:
        template = None
    write_json(work / "result-values.template.json", {
        "case_id": case_id,
        "output_contract_present": contract_present,
        "result_values": template,
        "instructions": "Copy result_values into the plan and replace nulls with supplied values; do not add undeclared keys to a closed contract.",
    })
    return 0


def substitute_placeholders(value, context, issues, path="result_values"):
    if isinstance(value, str):
        if value in PLACEHOLDERS:
            return copy.deepcopy(context[value])
        if re.fullmatch(r"@[A-Za-z_][A-Za-z0-9_]*", value):
            issues.error("unknown_placeholder", f"unknown placeholder {value}", path=path)
        return value
    if isinstance(value, list):
        return [substitute_placeholders(item, context, issues, f"{path}[{index}]")
                for index, item in enumerate(value)]
    if isinstance(value, dict):
        return {key: substitute_placeholders(item, context, issues, f"{path}.{key}")
                for key, item in value.items()}
    return value


def json_type_matches(value, expected):
    if expected == "string":
        return isinstance(value, str)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "null":
        return value is None
    return True


def validate_against_schema(value, schema, path, issues):
    if not isinstance(schema, dict):
        return
    expected = schema.get("type")
    expected_types = expected if isinstance(expected, list) else [expected] if expected else []
    if expected_types and not any(json_type_matches(value, item) for item in expected_types):
        issues.error("result_type_error", f"expected {expected_types}, got {type(value).__name__}", path=path)
        return
    if "const" in schema and value != schema["const"]:
        issues.error("result_const_error", f"value does not equal schema const {schema['const']!r}", path=path)
    if isinstance(schema.get("enum"), list) and value not in schema["enum"]:
        issues.error("result_enum_error", f"value is not in {schema['enum']!r}", path=path)
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                issues.error("result_required_missing", f"required field {name!r} is missing", path=path)
        for name, item in value.items():
            if name in properties:
                validate_against_schema(item, normalize_field_spec(properties[name]), f"{path}.{name}", issues)
            elif schema.get("additionalProperties", True) is False:
                issues.error("result_additional_key", f"undeclared key {name!r}", path=path)
            elif isinstance(schema.get("additionalProperties"), dict):
                validate_against_schema(item, schema["additionalProperties"], f"{path}.{name}", issues)
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            validate_against_schema(item, schema["items"], f"{path}[{index}]", issues)


def prune_closed_additional(value, schema, path, issues):
    """Recursively remove undeclared keys from closed schema objects."""
    if isinstance(value, dict) and isinstance(schema, dict):
        properties = schema.get("properties", {})
        for name in list(value):
            if name in properties:
                prune_closed_additional(value[name], normalize_field_spec(properties[name]),
                                        f"{path}.{name}", issues)
            elif schema.get("additionalProperties", True) is False:
                issues.error("result_extra_key_excluded", f"undeclared nested key {name!r} was excluded",
                             path=f"{path}.{name}")
                del value[name]
            elif isinstance(schema.get("additionalProperties"), dict):
                prune_closed_additional(value[name], schema["additionalProperties"],
                                        f"{path}.{name}", issues)
    elif isinstance(value, list) and isinstance(schema, dict) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            prune_closed_additional(item, schema["items"], f"{path}[{index}]", issues)
    return value


def construct_result(contract, raw_values, case_id, context, issues):
    fields = contract_fields(contract)
    if fields is None:
        issues.error("output_contract_unsupported", "cannot construct result from missing/unsupported output_contract")
        # Emergency metadata only; it is explicitly not claimed to be contract compliant.
        return {"case_id": case_id, "status": context["@status"]}
    schemas, required, closed, kind = fields
    # Harbor makes case_id mandatory even when a case-specific closed schema
    # does not repeat that platform-level field. Treat it as declared by Harbor,
    # rather than silently dropping it or reporting it as an additional key.
    if "case_id" not in schemas:
        schemas = {"case_id": {"type": "string"}, **schemas}
        required = set(required) | {"case_id"}
    validation_contract = copy.deepcopy(contract)
    if kind == "json_schema" and "case_id" not in contract.get("properties", {}):
        validation_contract.setdefault("properties", {})["case_id"] = {"type": "string"}
        validation_contract["required"] = sorted(set(validation_contract.get("required", [])) | {"case_id"})
    if not isinstance(raw_values, dict):
        issues.error("result_values_type", "plan result_values must be an object")
        raw_values = {}
    values = substitute_placeholders(raw_values, context, issues)
    result = {}
    for name in values:
        if name not in schemas and closed:
            issues.error("result_extra_key_excluded", f"undeclared key {name!r} was excluded", path=f"result_values.{name}")
    for name in schemas:
        if name == "case_id":
            if name in values and values[name] != case_id:
                issues.error("case_id_mismatch", "plan case_id value was replaced by case.json case_id", path="result_values.case_id")
            result[name] = case_id
        elif name in values:
            result[name] = copy.deepcopy(values[name])
        elif "default" in schemas[name]:
            result[name] = copy.deepcopy(schemas[name]["default"])
    if not closed:
        for name, value in values.items():
            if name not in result:
                result[name] = copy.deepcopy(value)
    for name in sorted(required):
        if name not in result or result[name] is None:
            issues.error("result_required_missing", f"required result field {name!r} is missing/null", path=f"result.{name}")
    if "case_id" in result and result["case_id"] != case_id:
        issues.error("case_id_mismatch", "result case_id differs from case.json", path="result.case_id")
    if kind == "json_schema":
        prune_closed_additional(result, validation_contract, "result", issues)
        validate_against_schema(result, validation_contract, "result", issues)
    else:
        for name, value in result.items():
            if name in schemas:
                prune_closed_additional(value, schemas[name], f"result.{name}", issues)
                validate_against_schema(value, schemas[name], f"result.{name}", issues)
    return result


# ---------------------------------------------------------------------------
# Font resolution and deterministic raster layout
# ---------------------------------------------------------------------------


class FontFace:
    def __init__(self, path: Path, index: int, size: int, requested, family, substituted, codepoints=None):
        self.path, self.index, self.size = path, index, size
        self.requested, self.family, self.substituted = requested, family, substituted
        try:
            self.font = ImageFont.truetype(str(path), size=size, index=index)
        except Exception as exc:
            raise LabelGuardError(f"cannot load font {path} index {index}: {exc}") from exc
        if codepoints is not None:
            self.codepoints = codepoints
        else:
            try:
                ttfont = TTFont(str(path), fontNumber=index, lazy=True)
                cmap = ttfont.getBestCmap() or {}
                self.codepoints = set(cmap)
                ttfont.close()
            except Exception as exc:
                raise LabelGuardError(f"cannot inspect font cmap {path} index {index}: {exc}") from exc

    @property
    def identity(self):
        return str(self.path), self.index, self.size

    def record(self):
        return {"path": str(self.path), "index": self.index, "size": self.size,
                "family": self.family, "requested": self.requested,
                "family_substitution": self.substituted}


class FontManager:
    def __init__(self, defaults, bases, issues):
        self.defaults = defaults
        self.bases = bases
        self.issues = issues
        self.cache = {}
        self.cmap_cache = {}

    def resolve(self, spec, family, size, index=None):
        if isinstance(spec, dict):
            data = spec
        elif spec is None:
            data = {}
        elif isinstance(spec, str):
            data = {"font": spec}
        else:
            raise LabelGuardError("font must be a path/family string or an object")
        font_value = data.get("path", data.get("font"))
        family_value = data.get("family", family)
        if index is None:
            index = data.get("index", data.get("ttc_index", self.defaults.get("font_index")))
        if index is not None and (isinstance(index, bool) or not isinstance(index, int) or index < 0):
            raise LabelGuardError("font/TTC index must be a non-negative integer")
        requested = font_value or family_value or self.defaults.get("font") or self.defaults.get("family")
        if not requested:
            requested = "sans-serif"
        path, resolved_family, substituted = None, None, False
        if font_value:
            possible = Path(font_value)
            looks_like_path = possible.is_absolute() or bool(possible.parent != Path(".")) or possible.suffix.lower() in {".ttf", ".otf", ".ttc", ".otc"}
            try:
                path = existing_path(font_value, self.bases, "font")
            except LabelGuardError:
                if looks_like_path:
                    raise
                family_value = font_value
        if path is None:
            family_value = family_value or "sans-serif"
            fc_match = shutil.which("fc-match")
            if not fc_match:
                raise LabelGuardError("fc-match is unavailable; provide an explicit font path")
            command = [fc_match, "-f", "%{file}\n%{index}\n%{family}\n", str(family_value)]
            try:
                completed = subprocess.run(command, check=True, capture_output=True, text=True, timeout=10)
                lines = completed.stdout.splitlines()
                if not lines or not lines[0]:
                    raise LabelGuardError(f"fc-match returned no font for {family_value}")
                path = Path(lines[0]).resolve()
                if index is None and len(lines) > 1 and lines[1].strip().isdigit():
                    index = int(lines[1].strip())
                resolved_family = lines[2].strip() if len(lines) > 2 else None
                requested_fold = str(family_value).casefold()
                families = [item.strip().casefold() for item in (resolved_family or "").split(",")]
                substituted = requested_fold not in families
            except (OSError, subprocess.SubprocessError) as exc:
                raise LabelGuardError(f"fc-match failed for {family_value}: {exc}") from exc
        if index is None:
            index = 0
        key = str(path), int(index), int(size), str(requested), str(resolved_family), bool(substituted)
        cmap_key = str(path), int(index)
        if key not in self.cache:
            face = FontFace(path, int(index), int(size), requested, resolved_family, substituted,
                            codepoints=self.cmap_cache.get(cmap_key))
            self.cmap_cache[cmap_key] = face.codepoints
            self.cache[key] = face
        return self.cache[key]

    def fallback_faces(self, size):
        specs = self.defaults.get("fallback_fonts", [])
        if not isinstance(specs, list):
            raise LabelGuardError("defaults.fallback_fonts must be a list")
        return [self.resolve(spec, None, size) for spec in specs]


def render_segment(face, text, color, italic):
    font = face.font
    ascent, descent = font.getmetrics()
    raw_bbox = font.getbbox(text, anchor="ls")
    if raw_bbox is None:
        raw_bbox = (0, -ascent, int(math.ceil(font.getlength(text))), descent)
    advance = float(font.getlength(text))
    min_x = min(0.0, float(raw_bbox[0]))
    max_x = max(advance, float(raw_bbox[2]), 0.0)
    min_y = min(float(-ascent), float(raw_bbox[1]))
    max_y = max(float(descent), float(raw_bbox[3]))
    pad = 2
    width = max(1, int(math.ceil(max_x - min_x)) + 2 * pad)
    height = max(1, int(math.ceil(max_y - min_y)) + 2 * pad)
    origin_x, origin_y = pad - min_x, pad - min_y
    tile = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    draw.text((origin_x, origin_y), text, font=font, fill=color, anchor="ls")
    layout_box = list(map(float, raw_bbox))
    if italic and text:
        shear = 0.22
        old_width, old_height = tile.size
        extra = int(math.ceil(shear * max(0, old_height - 1))) + 2
        # Forward map: x' = x + shear*(height-1-y).  Pillow wants its inverse.
        tile = tile.transform((old_width + extra, old_height), Image.Transform.AFFINE,
                              (1.0, shear, -shear * (old_height - 1), 0.0, 1.0, 0.0),
                              resample=Image.Resampling.BICUBIC)
        new_origin_x = origin_x + shear * (old_height - 1 - origin_y)
        shifts = [shear * (old_height - 1 - (origin_y + layout_box[1])),
                  shear * (old_height - 1 - (origin_y + layout_box[3]))]
        layout_box = [layout_box[0] + min(shifts), layout_box[1],
                      layout_box[2] + max(shifts), layout_box[3]]
        origin_x = new_origin_x
    return {
        "text": text, "face": face, "tile": tile, "advance": advance,
        "layout_bbox": layout_box, "tile_origin": [float(origin_x), float(origin_y)],
        "ascent": float(ascent), "descent": float(descent), "italic": bool(italic),
    }


def composite_at(base, tile, x, y):
    x, y = int(round(x)), int(round(y))
    left, top = max(0, x), max(0, y)
    right, bottom = min(base.width, x + tile.width), min(base.height, y + tile.height)
    if right <= left or bottom <= top:
        return
    cropped = tile.crop((left - x, top - y, right - x, bottom - y))
    base.alpha_composite(cropped, (left, top))


class LabelRenderer:
    def __init__(self, plan, input_dir, work, plan_path, issues):
        self.plan = plan
        self.defaults = plan.get("defaults", {})
        if not isinstance(self.defaults, dict):
            raise LabelGuardError("defaults must be an object")
        self.issues = issues
        self.fonts = FontManager(self.defaults, [plan_path.parent, input_dir, work], issues)
        self.mask_padding = finite_number(self.defaults.get("mask_padding", 2), "defaults.mask_padding")

    def font_arguments(self, label, run):
        spec = run.get("font", label.get("font", self.defaults.get("font")))
        family = run.get("family", label.get("family", self.defaults.get("family")))
        index = run.get("index", run.get("ttc_index", label.get("font_index")))
        return spec, family, index

    def layout_at_size(self, label, size):
        allow_fallback = bool(label.get("allow_fallback", self.defaults.get("allow_fallback", False)))
        color = rgba(label.get("color", self.defaults.get("color", "#000000")))
        line_spacing = finite_number(label.get("line_spacing", self.defaults.get("line_spacing", 4)), "line_spacing")
        lines, font_records, missing, fallback = [], [], set(), False
        for line_index, line in enumerate(label["lines"]):
            pen = 0.0
            segments = []
            runs = line.get("runs") or [{"text": line["text"]}]
            for run_index, run in enumerate(runs):
                script = run.get("script", "normal")
                if script not in ("normal", "super", "sub"):
                    raise LabelGuardError(f"label {label['label_id']} run script must be normal/super/sub")
                scale = finite_number(run.get("scale", 0.7 if script != "normal" else 1.0), "run.scale")
                if scale <= 0:
                    raise LabelGuardError("run.scale must be positive")
                run_size = max(1, int(round(size * scale)))
                spec, family, index = self.font_arguments(label, run)
                primary = self.fonts.resolve(spec, family, run_size, index)
                fallbacks = self.fonts.fallback_faces(run_size) if allow_fallback else []
                selected = []
                for char in run["text"]:
                    codepoint = ord(char)
                    face = primary
                    used_fallback = False
                    if codepoint not in primary.codepoints:
                        for candidate in fallbacks:
                            if codepoint in candidate.codepoints:
                                face, used_fallback = candidate, True
                                break
                        else:
                            missing.add(char)
                    fallback = fallback or used_fallback or primary.substituted
                    if selected and selected[-1][0].identity == face.identity:
                        selected[-1][1] += char
                    else:
                        selected.append([face, char])
                baseline_shift = -0.35 * size if script == "super" else 0.20 * size if script == "sub" else 0.0
                for face, text in selected:
                    segment = render_segment(face, text, color, bool(run.get("italic", False)))
                    segment.update({"pen": pen, "baseline_shift": baseline_shift,
                                    "run_index": run_index, "script": script, "scale": scale})
                    segments.append(segment)
                    font_records.append({"line_index": line_index, "run_index": run_index,
                                         "text": text, "fallback": face.identity != primary.identity,
                                         **face.record()})
                    pen += segment["advance"]
            if not segments:
                # Preserve an explicitly empty line without inventing characters.
                spec, family, index = self.font_arguments(label, {})
                face = self.fonts.resolve(spec, family, size, index)
                segments = [render_segment(face, "", color, False)]
                segments[0].update({"pen": 0.0, "baseline_shift": 0.0, "run_index": 0,
                                    "script": "normal", "scale": 1.0})
            tile_boxes, layout_boxes = [], []
            for segment in segments:
                x = segment["pen"]
                shift = segment["baseline_shift"]
                origin_x, origin_y = segment["tile_origin"]
                tile = segment["tile"]
                tile_boxes.append([x - origin_x, shift - origin_y,
                                   x - origin_x + tile.width, shift - origin_y + tile.height])
                lb = segment["layout_bbox"]
                layout_boxes.append([x + lb[0], shift + lb[1], x + lb[2], shift + lb[3]])
                tile_boxes.append([x, shift - segment["ascent"], x + segment["advance"],
                                   shift + segment["descent"]])
            tile_boxes.append([0.0, 0.0, pen, 0.0])
            full_bounds = union_box(tile_boxes)
            origin_x, baseline = -full_bounds[0], -full_bounds[1]
            width = max(1, int(math.ceil(full_bounds[2] - full_bounds[0])))
            height = max(1, int(math.ceil(full_bounds[3] - full_bounds[1])))
            image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            for segment in segments:
                absolute_baseline = [origin_x + segment["pen"], baseline + segment["baseline_shift"]]
                segment["line_baseline"] = absolute_baseline
                composite_at(image, segment["tile"],
                             absolute_baseline[0] - segment["tile_origin"][0],
                             absolute_baseline[1] - segment["tile_origin"][1])
            ink = image.getchannel("A").getbbox()
            layout_bbox = union_box(layout_boxes)
            if layout_bbox:
                layout_bbox = [layout_bbox[0] + origin_x, layout_bbox[1] + baseline,
                               layout_bbox[2] + origin_x, layout_bbox[3] + baseline]
            lines.append({
                "line_index": line_index, "image": image, "segments": segments,
                "advance": float(pen), "baseline": float(baseline),
                "layout_bbox": layout_bbox, "ink_bbox": list(ink) if ink else None,
                "width": width, "height": height,
            })
        return {"lines": lines, "line_spacing": line_spacing, "font_records": font_records,
                "missing": sorted(missing), "fallback": fallback, "size": size}

    def render_label(self, label, canvas_size):
        layout_box = bbox(label["layout_box"], f"label {label['label_id']} layout_box")
        padding = padding_values(label.get("padding", self.defaults.get("padding", 0)))
        content = [layout_box[0] + padding[3], layout_box[1] + padding[0],
                   layout_box[2] - padding[1], layout_box[3] - padding[2]]
        if content[2] < content[0] or content[3] < content[1]:
            raise LabelGuardError(f"label {label['label_id']} padding consumes layout_box")
        requested_size = label.get("size", self.defaults.get("size", 24))
        minimum_size = label.get("min_size", self.defaults.get("min_size", 8))
        if any(isinstance(item, bool) or not isinstance(item, int) for item in (requested_size, minimum_size)):
            raise LabelGuardError("font size and min_size must be integers")
        if requested_size < 1 or minimum_size < 1 or minimum_size > requested_size:
            raise LabelGuardError("font sizes must satisfy 1 <= min_size <= size")
        content_width, content_height = content[2] - content[0], content[3] - content[1]
        selected, fitted = None, False
        for size in range(requested_size, minimum_size - 1, -1):
            candidate = self.layout_at_size(label, size)
            width = max((line["width"] for line in candidate["lines"]), default=0)
            height = sum(line["height"] for line in candidate["lines"])
            height += candidate["line_spacing"] * max(0, len(candidate["lines"]) - 1)
            if width <= content_width and height <= content_height:
                selected, fitted = candidate, True
                break
        if selected is None:
            selected = self.layout_at_size(label, minimum_size)
        paragraph_width = max((line["width"] for line in selected["lines"]), default=0)
        paragraph_height = sum(line["height"] for line in selected["lines"])
        paragraph_height += selected["line_spacing"] * max(0, len(selected["lines"]) - 1)
        align = label.get("align", "left")
        valign = label.get("valign", "top")
        if align not in ("left", "center", "right") or valign not in ("top", "center", "bottom"):
            raise LabelGuardError(f"label {label['label_id']} has invalid align/valign")
        if valign == "top":
            y = content[1]
        elif valign == "center":
            y = content[1] + (content_height - paragraph_height) / 2
        else:
            y = content[3] - paragraph_height
        line_records, all_ink, all_line_boxes = [], [], []
        for line in selected["lines"]:
            if align == "left":
                x = content[0]
            elif align == "center":
                x = content[0] + (content_width - line["width"]) / 2
            else:
                x = content[2] - line["width"]
            line_box = [x, y, x + line["width"], y + line["height"]]
            ink = None
            if line["ink_bbox"]:
                ib = line["ink_bbox"]
                ink = [x + ib[0], y + ib[1], x + ib[2], y + ib[3]]
                all_ink.append(ink)
            all_line_boxes.append(line_box)
            segment_records = []
            for segment in line["segments"]:
                baseline = segment["line_baseline"]
                absolute = [x + baseline[0], y + baseline[1]]
                segment["absolute_baseline"] = absolute
                segment_records.append({
                    "run_index": segment["run_index"], "text": segment["text"],
                    "script": segment["script"], "scale": segment["scale"], "italic": segment["italic"],
                    "baseline": absolute, "advance": segment["advance"],
                    "layout_bbox": segment["layout_bbox"],
                    "font": segment["face"].record(),
                })
            line_records.append({
                "line_index": line["line_index"], "text": label["lines"][line["line_index"]]["text"],
                "bbox": line_box, "layout_bbox": ([x + line["layout_bbox"][0], y + line["layout_bbox"][1],
                                                   x + line["layout_bbox"][2], y + line["layout_bbox"][3]]
                                                  if line["layout_bbox"] else None),
                "ink_bbox": ink, "baseline": y + line["baseline"], "advance": line["advance"],
                "segments": segment_records,
            })
            y += line["height"] + selected["line_spacing"]
        for line_index, left in enumerate(line_records):
            for right in line_records[line_index + 1:]:
                if left["ink_bbox"] and right["ink_bbox"] and intersection_area(left["ink_bbox"], right["ink_bbox"]) > 0:
                    self.issues.error("line_ink_overlap", f"visual lines {left['line_index']} and {right['line_index']} overlap",
                                      label_id=label["label_id"])
        paragraph_box = union_box(all_line_boxes)
        ink_box = union_box(all_ink)
        canvas_box = [0, 0, canvas_size[0], canvas_size[1]]
        overflow = not fitted
        if paragraph_box and (paragraph_box[0] < layout_box[0] or paragraph_box[1] < layout_box[1]
                              or paragraph_box[2] > layout_box[2] or paragraph_box[3] > layout_box[3]):
            overflow = True
        canvas_overflow = bool(paragraph_box and (paragraph_box[0] < 0 or paragraph_box[1] < 0
                                                  or paragraph_box[2] > canvas_box[2]
                                                  or paragraph_box[3] > canvas_box[3]))
        if selected["missing"]:
            self.issues.error("missing_glyph", "missing glyphs: " + " ".join(
                f"U+{ord(char):04X} {char!r}" for char in selected["missing"]),
                label_id=label["label_id"])
        strict = bool(label.get("strict_font", self.defaults.get("strict_font", False)))
        if strict and selected["fallback"]:
            self.issues.error("strict_font_fallback", "strict font policy forbids family/character fallback",
                              label_id=label["label_id"])
        if overflow:
            self.issues.error("layout_overflow", "text does not fit layout_box at min_size or exceeds padding",
                              label_id=label["label_id"])
        if canvas_overflow:
            self.issues.error("canvas_overflow", "text layout extends beyond the source canvas",
                              label_id=label["label_id"])
        return {"label_id": label["label_id"], "selected": selected, "layout_box": layout_box,
                "content_box": content, "paragraph_box": paragraph_box, "ink_box": ink_box,
                "lines": line_records, "font_size": selected["size"], "fitted": fitted,
                "overflow": overflow, "canvas_overflow": canvas_overflow,
                "font_records": selected["font_records"], "missing_glyphs": selected["missing"],
                "fallback_used": selected["fallback"], "padding": padding}


# ---------------------------------------------------------------------------
# Plan validation and render pipeline
# ---------------------------------------------------------------------------


def validate_plan(plan, case_id):
    if not isinstance(plan, dict):
        raise LabelGuardError("edit plan must be a JSON object")
    if str(plan.get("schema_version")) != SCHEMA_VERSION:
        raise LabelGuardError(f"plan schema_version must be {SCHEMA_VERSION!r}")
    if plan.get("case_id") != case_id:
        raise LabelGuardError("plan case_id does not exactly match case.json")
    if plan.get("language_version") not in ("zh", "en", "bilingual"):
        raise LabelGuardError("plan language_version must be zh, en, or bilingual")
    for field in ("language_version_raw", "language_version_source", "source_image"):
        if not isinstance(plan.get(field), str) or not plan[field]:
            raise LabelGuardError(f"plan {field} must be a non-empty string copied from input evidence")
    if "language_order" in plan:
        order = plan["language_order"]
        if (not isinstance(order, list) or len(order) != 2 or set(order) != {"zh", "en"}):
            raise LabelGuardError("language_order must be an explicit [zh,en] or [en,zh]; omit it if not given")
        if plan["language_version"] != "bilingual":
            raise LabelGuardError("language_order is meaningful only for an explicitly bilingual output")
    labels = plan.get("labels")
    if not isinstance(labels, list) or not labels:
        raise LabelGuardError("plan labels must be a non-empty list")
    ids = set()
    bilingual_seen = set()
    for label in labels:
        if not isinstance(label, dict) or not isinstance(label.get("label_id"), str) or not label["label_id"]:
            raise LabelGuardError("every label needs a non-empty label_id")
        if label["label_id"] in ids:
            raise LabelGuardError(f"duplicate label_id: {label['label_id']}")
        ids.add(label["label_id"])
        for field in ("object", "original_text", "target_text"):
            if not isinstance(label.get(field), str):
                raise LabelGuardError(f"label {label['label_id']} {field} must be a string")
        version = label.get("language_version", plan["language_version"])
        if version != plan["language_version"]:
            raise LabelGuardError(f"label {label['label_id']} would emit a second/unrequested language version")
        targets = label.get("targets", {})
        if not isinstance(targets, dict) or any(key not in ("zh", "en") or not isinstance(value, str)
                                               for key, value in targets.items()):
            raise LabelGuardError(f"label {label['label_id']} targets must contain only supplied zh/en strings")
        if version in ("zh", "en") and version in targets and label["target_text"] != targets[version]:
            raise LabelGuardError(f"label {label['label_id']} target_text differs from targets.{version}")
        joiner = label.get("layout_joiner", "")
        if not isinstance(joiner, str):
            raise LabelGuardError(f"label {label['label_id']} layout_joiner must be a string")
        lines = label.get("lines")
        if not isinstance(lines, list) or not lines:
            raise LabelGuardError(f"label {label['label_id']} lines must be non-empty")
        language_events = []
        for line in lines:
            if not isinstance(line, dict) or not isinstance(line.get("text"), str):
                raise LabelGuardError(f"label {label['label_id']} every line needs text")
            if "language" in line and line["language"] not in ("zh", "en"):
                raise LabelGuardError("line language, when supplied, must be zh or en")
            if "\n" in line["text"] or "\r" in line["text"]:
                raise LabelGuardError("line.text cannot contain a newline; use separate lines and an explicit joiner")
            runs = line.get("runs")
            if runs is not None:
                if not isinstance(runs, list) or not runs:
                    raise LabelGuardError("runs must be a non-empty list when supplied")
                for run in runs:
                    if not isinstance(run, dict) or not isinstance(run.get("text"), str):
                        raise LabelGuardError("every run needs a text string")
                    if "language" in run and run["language"] not in ("zh", "en"):
                        raise LabelGuardError("run language, when supplied, must be zh or en")
                if "".join(run["text"] for run in runs) != line["text"]:
                    raise LabelGuardError(f"label {label['label_id']} runs do not conserve line.text")
                for run in runs:
                    language = run.get("language", line.get("language"))
                    if language and run["text"]:
                        language_events.append(language)
            elif line.get("language") and line["text"]:
                language_events.append(line["language"])
        if version in ("zh", "en"):
            wrong = sorted(set(language_events) - {version})
            if wrong:
                raise LabelGuardError(
                    f"label {label['label_id']} declares unrequested language(s) {wrong} for {version} output")
        else:
            bilingual_seen.update(language_events)
            if all(key in targets for key in ("zh", "en")):
                for language in ("zh", "en"):
                    if targets[language] not in label["target_text"]:
                        raise LabelGuardError(
                            f"label {label['label_id']} bilingual target_text omits the supplied {language} target")
                compressed = []
                for language in language_events:
                    if not compressed or compressed[-1] != language:
                        compressed.append(language)
                if set(compressed) != {"zh", "en"}:
                    raise LabelGuardError(
                        f"label {label['label_id']} must explicitly render both supplied languages")
                if "language_order" in plan and compressed != plan["language_order"]:
                    raise LabelGuardError(
                        f"label {label['label_id']} visible language order {compressed} differs from {plan['language_order']}")
        if joiner.join(line["text"] for line in lines) != label["target_text"]:
            raise LabelGuardError(f"label {label['label_id']} joined lines do not conserve target_text")
        bbox(label["layout_box"], f"label {label['label_id']} layout_box")
        if "old_bbox" in label:
            bbox(label["old_bbox"], f"label {label['label_id']} old_bbox")
        if "erase_boxes" in label:
            if not isinstance(label["erase_boxes"], list):
                raise LabelGuardError("erase_boxes must be a list")
            for item in label["erase_boxes"]:
                raw = item.get("bbox") if isinstance(item, dict) else item
                bbox(raw, f"label {label['label_id']} erase box")
    if plan["language_version"] == "bilingual" and bilingual_seen != {"zh", "en"}:
        raise LabelGuardError("bilingual output must contain explicitly tagged Chinese and English text")
    protected = plan.get("protected_regions", [])
    if not isinstance(protected, list):
        raise LabelGuardError("protected_regions must be a list")
    protected_ids = set()
    for region in protected:
        if not isinstance(region, dict) or not isinstance(region.get("id"), str) or not region["id"]:
            raise LabelGuardError("every protected region needs an id independent of label_id")
        if region["id"] in protected_ids:
            raise LabelGuardError(f"duplicate protected region id: {region['id']}")
        protected_ids.add(region["id"])
        if not isinstance(region.get("kind"), str):
            raise LabelGuardError("protected region kind must be a string")
        bbox(region["bbox"], f"protected region {region['id']}")
    # language_order is preserved as input evidence, never inferred or used to
    # synthesize/reorder text. Independent review checks the visible sequence.
    if not isinstance(plan.get("result_values", {}), dict):
        raise LabelGuardError("result_values must be an object")
    return plan


def source_reference_value(reference, case, input_dir):
    """Resolve an exact case JSON Pointer or an explicit task.md line range.

    Returns (found, value). Task references return only the selected source text;
    the caller performs an exact substring check without normalizing either side.
    """
    if not isinstance(reference, str):
        return False, None
    if reference.startswith("case.json:"):
        pointer = reference[len("case.json:"):]
        if pointer == "":
            return True, case
        if not pointer.startswith("/"):
            return False, None
        current = case
        try:
            for raw_token in pointer[1:].split("/"):
                token = raw_token.replace("~1", "/").replace("~0", "~")
                if isinstance(current, dict):
                    current = current[token]
                elif isinstance(current, list):
                    if not re.fullmatch(r"0|[1-9][0-9]*", token):
                        return False, None
                    current = current[int(token)]
                else:
                    return False, None
            return True, current
        except (KeyError, IndexError):
            return False, None
    match = re.fullmatch(r"task\.md:L([1-9][0-9]*)(?:-L?([1-9][0-9]*))?", reference)
    if match:
        task_path = input_dir / "task.md"
        if not task_path.is_file():
            return False, None
        first = int(match.group(1))
        last = int(match.group(2) or first)
        if last < first:
            return False, None
        lines = task_path.read_text(encoding="utf-8").splitlines()
        if last > len(lines):
            return False, None
        return True, "\n".join(lines[first - 1:last])
    return False, None


def verify_source_binding(plan, case, input_dir, issues):
    """Bind plan text/language to independent input, not to the plan itself."""
    language_reference = plan.get("language_version_source")
    found, source_language = source_reference_value(language_reference, case, input_dir)
    raw_language = plan.get("language_version_raw")
    if not found:
        issues.error("language_source_missing", "language_version_source cannot be resolved against case.json/task.md",
                     reference=language_reference)
    elif language_reference.startswith("case.json:"):
        if source_language != raw_language:
            issues.error("language_source_mismatch", "language_version_raw differs from the referenced input value",
                         reference=language_reference)
        if source_language in ("zh", "en", "bilingual") and plan["language_version"] != source_language:
            issues.error("language_version_mismatch", "canonical language_version differs from the explicit input value",
                         reference=language_reference)
    elif isinstance(raw_language, str) and raw_language not in source_language:
        issues.error("language_source_mismatch", "language_version_raw is not present in the referenced task.md lines",
                     reference=language_reference)
    for label in plan["labels"]:
        targets = label.get("targets", {})
        target_sources = label.get("target_sources")
        if target_sources is None and isinstance(label.get("target_text_source"), str):
            target_sources = {label.get("language_version", plan["language_version"]): label["target_text_source"]}
        if not isinstance(target_sources, dict):
            target_sources = {}
        required_languages = set(targets)
        version = label.get("language_version", plan["language_version"])
        if version in ("zh", "en"):
            required_languages.add(version)
        for language in sorted(required_languages):
            reference = target_sources.get(language)
            if not reference:
                issues.error("target_source_missing", f"no independent source reference for {language} target",
                             label_id=label["label_id"], language=language)
                continue
            found, source_value = source_reference_value(reference, case, input_dir)
            expected = targets.get(language, label["target_text"] if language == version else None)
            if not found:
                issues.error("target_source_missing", "target source reference cannot be resolved",
                             label_id=label["label_id"], language=language, reference=reference)
            elif reference.startswith("case.json:"):
                if source_value != expected:
                    issues.error("target_source_mismatch", "target text differs from the referenced case input",
                                 label_id=label["label_id"], language=language, reference=reference)
            elif not isinstance(expected, str) or expected not in source_value:
                issues.error("target_source_mismatch", "target text is not present in the referenced task.md lines",
                             label_id=label["label_id"], language=language, reference=reference)


def erase_entries(label):
    raw_entries = label.get("erase_boxes")
    if raw_entries is None:
        raw_entries = [label["old_bbox"]] if "old_bbox" in label else []
    result = []
    for item in raw_entries:
        if isinstance(item, dict):
            result.append((item["bbox"], item))
        else:
            result.append((item, {}))
    return result


def load_plate(plan, source_size, input_dir, work, plan_path, issues):
    record = plan.get("background_plate")
    if record is None:
        return None, None
    if not isinstance(record, dict) or not isinstance(record.get("path"), str):
        raise LabelGuardError("background_plate needs path, tool_record, and provenance")
    for field in ("tool_record", "provenance"):
        if field not in record:
            raise LabelGuardError(f"background_plate.{field} is required")
    path = existing_path(record["path"], [work, input_dir, plan_path.parent], "background plate")
    tool_record = record["tool_record"]
    if isinstance(tool_record, str):
        tool_path = existing_path(tool_record, [work, input_dir, plan_path.parent], "plate tool record")
        tool_record = {"path": str(tool_path), "sha256": sha256_file(tool_path), "record": load_json(tool_path)}
    with Image.open(path) as image:
        plate = image.convert("RGBA")
        original_size = list(image.size)
    resized = list(plate.size) != list(source_size)
    if resized:
        plate = plate.resize(source_size, Image.Resampling.LANCZOS)
    metadata = {"path": str(path), "sha256": sha256_file(path), "original_size": original_size,
                "composited_size": list(source_size), "resampled": resized,
                "resampling": "LANCZOS" if resized else None, "tool_record": tool_record,
                "provenance": copy.deepcopy(record["provenance"])}
    return plate, metadata


def output_spec(plan, output_dir):
    output = plan.get("output", {})
    if isinstance(output, str):
        output = {"image": output}
    if not isinstance(output, dict):
        raise LabelGuardError("output must be an object or image filename string")
    image_value = output.get("image", "output.png")
    image_path = resolved_under(output_dir, image_value, "output.image")
    if image_path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
        raise LabelGuardError("output image must end in .png, .jpg, or .jpeg")
    svg_value = output.get("editable_svg")
    preview_value = output.get("preview")
    svg_path = resolved_under(output_dir, svg_value, "output.editable_svg") if svg_value else None
    preview_path = resolved_under(output_dir, preview_value, "output.preview") if preview_value else None
    if svg_path and svg_path.suffix.lower() != ".svg":
        raise LabelGuardError("editable_svg must end in .svg")
    if preview_path and preview_path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
        raise LabelGuardError("preview must be a real PNG/JPG path")
    return image_path, svg_path, preview_path


def check_output_image_closure(output_dir, output_path, svg_path, preview_path, issues):
    """Reject extra raster deliverables, including an unrequested language version."""
    allowed = {output_path.resolve()}
    if preview_path:
        allowed.add(preview_path.resolve())
    if svg_path:
        # The editable SVG uses a real cleaned-raster background, not a second
        # language rendering. It is allowed only when the contract requested SVG.
        allowed.add((output_dir / f"{svg_path.stem}.background.png").resolve())
    unexpected = []
    for path in output_dir.rglob("*"):
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES and path.resolve() not in allowed:
            unexpected.append(str(path.resolve()))
            issues.error("unrequested_image_artifact", "output contains an image outside the requested image/preview/SVG contract",
                         path=str(path.resolve()))
    return sorted(unexpected)


def result_context(case_id, output_path, output_dir, status, audit, svg_path=None, preview_path=None):
    uncertainty = []
    for item in audit.get("errors", []):
        uncertainty.append(f"ERROR {item['code']}: {item['message']}")
    for item in audit.get("warnings", []):
        uncertainty.append(f"WARNING {item['code']}: {item['message']}")
    visual = audit.get("visual_review", {})
    if visual.get("status", "pending") != "pass":
        uncertainty.append("VISUAL REVIEW PENDING: old lettering, arrows, and non-target appearance require independent review")
    return {
        "@case_id": case_id,
        "@output_image": str(output_path),
        "@label_audit": str(output_dir / "label-audit.json"),
        "@status": status,
        "@sources": copy.deepcopy(audit.get("sources", [])),
        "@uncertainty": uncertainty,
        "@change_records": copy.deepcopy(audit.get("change_records", [])),
        "@editable_svg": str(svg_path) if svg_path else None,
        "@preview_image": str(preview_path) if preview_path else None,
    }


def make_early_result(case, case_id, plan, output_path, output_dir, work):
    audit = {"sources": [], "errors": [], "warnings": [], "change_records": [],
             "visual_review": {"status": "pending"}}
    svg, preview = None, None
    try:
        _image, svg, preview = output_spec(plan, output_dir)
    except LabelGuardError:
        pass
    issues = Issues()
    context = result_context(case_id, output_path, output_dir, "needs_review", audit, svg, preview)
    result = construct_result(case.get("output_contract"), plan.get("result_values", {}),
                              case_id, context, issues)
    write_json(output_dir / "result.json", result)
    write_json(work / "early-result-errors.json", {
        "created_at": utc_now(), "status": "needs_review",
        "note": "Provisional result was written before decoding/rendering. These are provisional contract diagnostics, not final audit errors.",
        "errors": issues.errors, "warnings": issues.warnings,
    })


def non_target_analysis(source, output, mask, output_path, resampled, work):
    before, after = np.asarray(source).astype(np.int16), np.asarray(output).astype(np.int16)
    difference = np.abs(before - after)
    changed = np.any(difference > 0, axis=2)
    outside = changed & (mask == 0)
    lossy = output_path.suffix.lower() in (".jpg", ".jpeg")
    identity_provable = not lossy and not resampled
    if lossy:
        reason = "JPEG encoding is lossy; numeric differences are reported, not pixel-identity proof"
    elif resampled:
        reason = "background plate resampling was involved; no full-image identity proof is claimed"
    else:
        reason = "PNG/non-resampled pipeline permits decoded RGBA comparison outside the predeclared mask"
    summary = {
        "comparison_space": "decoded RGBA", "mask_source": "erase boxes plus rendered line tiles expanded by mask_padding; never derived from observed diff",
        "changed_pixels": int(changed.sum()), "outside_mask_changed_pixels": int(outside.sum()),
        "outside_mask_total_pixels": int((mask == 0).sum()),
        "outside_mask_max_channel_difference": int(difference[mask == 0].max()) if np.any(mask == 0) else 0,
        "outside_mask_mean_absolute_channel_difference": float(difference[mask == 0].mean()) if np.any(mask == 0) else 0.0,
        "pixel_identity_provable": identity_provable,
        "outside_pixel_identical": bool(not outside.any()),
        "proof_limitation": reason, "block_size": 128, "block_hashes_file": str(work / "non-target-blocks.json"),
    }
    blocks = []
    height, width = mask.shape
    for y in range(0, height, 128):
        for x in range(0, width, 128):
            tile_mask = mask[y:min(y + 128, height), x:min(x + 128, width)]
            if not np.any(tile_mask == 0):
                continue
            records = []
            for array in (before, after):
                tile = array[y:min(y + 128, height), x:min(x + 128, width)].copy()
                tile[tile_mask != 0] = 0
                digest = hashlib.sha256()
                digest.update(f"{x},{y},{tile.shape[1]},{tile.shape[0]},RGBA".encode("ascii"))
                digest.update(tile_mask.tobytes())
                digest.update(tile.astype(np.uint8).tobytes())
                records.append(digest.hexdigest())
            tile_outside = outside[y:min(y + 128, height), x:min(x + 128, width)]
            blocks.append({"bbox": [x, y, min(x + 128, width), min(y + 128, height)],
                           "source_sha256": records[0], "output_sha256": records[1],
                           "identical": records[0] == records[1],
                           "outside_mask_changed_pixels": int(tile_outside.sum())})
    write_json(work / "non-target-blocks.json", {"case_scoped_blocks": blocks, "summary": summary})
    summary["blocks"] = len(blocks)
    summary["different_blocks"] = sum(not item["identical"] for item in blocks)
    return summary, difference, outside


def save_debug_and_crops(source, final, rendered_labels, protected, erase_by_label, output_dir):
    crops_dir = output_dir / "label-crops"
    crops_dir.mkdir(parents=True, exist_ok=True)
    contact_rows, crop_records = [], []
    for index, rendered in enumerate(rendered_labels):
        label_id = rendered["label_id"]
        boxes = [rendered["layout_box"], rendered["paragraph_box"], rendered["ink_box"]]
        boxes.extend(item[0] for item in erase_by_label.get(label_id, []))
        crop_box = clip_box(expand_box(union_box(boxes), 12), source.width, source.height)
        if crop_box is None:
            crop_box = [0, 0, source.width, source.height]
        before = source.crop(tuple(crop_box))
        after = final.crop(tuple(crop_box))
        stem = f"{index:03d}-{safe_component(label_id)}"
        before_path, after_path = crops_dir / f"{stem}-before.png", crops_dir / f"{stem}-after.png"
        before.save(before_path, "PNG")
        after.save(after_path, "PNG")
        crop_records.append({"label_id": label_id, "bbox": crop_box,
                             "before": str(before_path), "after": str(after_path)})
        contact_rows.append((label_id, before, after))
    row_heights, row_widths = [], []
    for _label_id, before, after in contact_rows:
        scale = min(1.0, 420 / max(1, before.width), 180 / max(1, before.height))
        size = (max(1, round(before.width * scale)), max(1, round(before.height * scale)))
        row_heights.append(size[1] + 34)
        row_widths.append(size[0] * 2 + 30)
    sheet = Image.new("RGB", (max(460, max(row_widths, default=0) + 20), sum(row_heights) + 20), "white")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()
    y = 10
    for (label_id, before, after), row_height in zip(contact_rows, row_heights):
        scale = min(1.0, 420 / max(1, before.width), 180 / max(1, before.height))
        size = (max(1, round(before.width * scale)), max(1, round(before.height * scale)))
        draw.text((10, y), f"{diagnostic_text(label_id)} | BEFORE", fill="black", font=font)
        draw.text((size[0] + 25, y), "AFTER", fill="black", font=font)
        sheet.paste(before.convert("RGB").resize(size), (10, y + 18))
        sheet.paste(after.convert("RGB").resize(size), (size[0] + 25, y + 18))
        y += row_height
    sheet_path = output_dir / "before-after-labels.png"
    sheet.save(sheet_path, "PNG")
    debug = final.convert("RGB")
    overlay = Image.new("RGBA", debug.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for rendered in rendered_labels:
        draw.rectangle(tuple(rendered["layout_box"]), outline=(0, 100, 255, 255), width=2)
        if rendered["ink_box"]:
            draw.rectangle(tuple(rendered["ink_box"]), outline=(0, 200, 0, 255), width=1)
        draw.text((rendered["layout_box"][0] + 2, rendered["layout_box"][1] + 2),
                  diagnostic_text(rendered["label_id"]), fill=(0, 70, 220, 255), font=font)
        for raw, _options in erase_by_label.get(rendered["label_id"], []):
            draw.rectangle(tuple(raw), outline=(255, 140, 0, 255), width=1)
    for region in protected:
        draw.rectangle(tuple(region["bbox"]), outline=(255, 0, 180, 255), width=2)
        draw.text((region["bbox"][0] + 2, region["bbox"][1] + 2), diagnostic_text(region["id"]),
                  fill=(180, 0, 120, 255), font=font)
    debug = Image.alpha_composite(debug.convert("RGBA"), overlay).convert("RGB")
    debug_path = output_dir / "layout-debug.png"
    debug.save(debug_path, "PNG")
    return crop_records, sheet_path, debug_path


def create_svg(plan, rendered_labels, cleaned_background, svg_path, output_dir):
    background_path = output_dir / f"{svg_path.stem}.background.png"
    cleaned_background.save(background_path, "PNG")
    width, height = cleaned_background.size
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '  <!-- editable_scope=labels/background raster; each logical run is an SVG text element -->',
        f'  <image id="cleaned-background" x="0" y="0" width="{width}" height="{height}" xlink:href={quoteattr(background_path.name)}/>',
        '  <g id="editable-labels">',
    ]
    for rendered in rendered_labels:
        parts.append(f'    <g id={quoteattr("label-" + rendered["label_id"])}>')
        label = next(item for item in plan["labels"] if item["label_id"] == rendered["label_id"])
        color = rgba(label.get("color", plan.get("defaults", {}).get("color", "#000000")))
        color_value = "#{:02x}{:02x}{:02x}".format(*color[:3])
        for line in rendered["lines"]:
            by_run = {}
            for segment in line["segments"]:
                by_run.setdefault(segment["run_index"], []).append(segment)
            for run_index, segments in sorted(by_run.items()):
                first = segments[0]
                attrs = {
                    "data-label-id": rendered["label_id"], "data-line-index": str(line["line_index"]),
                    "data-run-index": str(run_index), "x": str(first["baseline"][0]),
                    "y": str(first["baseline"][1]), "fill": color_value,
                    "font-size": str(first["font"]["size"]),
                    "font-style": "italic" if first.get("italic") else "normal",
                    "xml:space": "preserve",
                }
                attr_text = " ".join(f"{key}={quoteattr(str(value))}" for key, value in attrs.items())
                tspans = []
                for segment in segments:
                    family = segment["font"].get("family") or Path(segment["font"]["path"]).stem
                    tspans.append(
                        f'<tspan x="{segment["baseline"][0]}" y="{segment["baseline"][1]}" '
                        f'font-family={quoteattr(family)} font-size="{segment["font"]["size"]}">'
                        f'{xml_escape(segment["text"])}</tspan>'
                    )
                parts.append(f"      <text {attr_text}>{''.join(tspans)}</text>")
        parts.append("    </g>")
    parts.extend(["  </g>", "</svg>", ""])
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    svg_path.write_text("\n".join(parts), encoding="utf-8")
    return background_path


def save_preview_image(image, path):
    if path.suffix.lower() in (".jpg", ".jpeg"):
        image.convert("RGB").save(path, "JPEG", quality=95)
    else:
        image.save(path, "PNG")


def render_svg_preview(svg_path, preview_path, final_image, issues):
    """Return (preview source, SVG check record) and always save a real image."""
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    rsvg = shutil.which("rsvg-convert") if preview_path.suffix.lower() == ".png" else None
    convert = shutil.which("convert")
    renderer = None
    command = None
    if rsvg:
        renderer = "rsvg-convert"
        command = [rsvg, str(svg_path), "-o", str(preview_path)]
    elif convert:
        renderer = "convert"
        # ImageMagick resolves the SVG's relative background beside the process
        # working directory, so run from the SVG's own directory.
        command = [convert, svg_path.name, str(preview_path)]
    if command:
        try:
            completed = subprocess.run(command, cwd=str(svg_path.parent), capture_output=True,
                                       text=True, timeout=30)
            if completed.returncode == 0 and preview_path.is_file():
                with Image.open(preview_path) as check:
                    check.verify()
                return f"svg_{renderer}", {
                    "status": "rendered", "renderer": renderer,
                    "preview_path": str(preview_path), "preview_sha256": sha256_file(preview_path),
                    "visual_equivalence_checked": False,
                }
            issues.error("svg_renderer_failed", f"{renderer} failed: {completed.stderr.strip()}")
        except (OSError, subprocess.SubprocessError) as exc:
            issues.error("svg_renderer_failed", f"SVG renderer {renderer} failed: {exc}")
    else:
        issues.error("svg_renderer_unavailable", "neither rsvg-convert nor ImageMagick convert is available; SVG rendering was not checked and the result cannot pass")
    save_preview_image(final_image, preview_path)
    status = "render_failed" if renderer else "unchecked_no_renderer"
    return "deterministic_bitmap", {"status": status, "renderer": renderer,
                                    "preview_path": str(preview_path),
                                    "visual_equivalence_checked": False}


def command_render(args) -> int:
    input_dir, work, output_dir = Path(args.input_dir), Path(args.work), Path(args.output_dir)
    work.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    case, case_id = read_case(input_dir)
    plan_path = Path(args.plan)
    plan = load_json(plan_path)
    output_path, svg_path, preview_path = output_spec(plan, output_dir)
    # This write deliberately precedes source decoding, fonts, and expensive layout.
    make_early_result(case, case_id, plan, output_path, output_dir, work)
    validate_plan(plan, case_id)
    issues = Issues()
    verify_source_binding(plan, case, input_dir, issues)
    source_path = resolved_under(input_dir, plan["source_image"], "source_image")
    if not source_path.is_file():
        raise LabelGuardError(f"source image not found: {source_path}")
    source_sha = sha256_file(source_path)
    if plan.get("source_sha256") not in (None, source_sha):
        issues.error("source_hash_mismatch", "source_sha256 does not match the actual source image")
    with Image.open(source_path) as opened:
        source_format = opened.format
        source = opened.convert("RGBA")
    cleaned = source.copy()
    plate, plate_metadata = load_plate(plan, source.size, input_dir, work, plan_path, issues)
    renderer = LabelRenderer(plan, input_dir, work, plan_path, issues)
    protected = plan.get("protected_regions", [])
    erase_mask = Image.new("L", source.size, 0)
    erase_draw = ImageDraw.Draw(erase_mask)
    erase_by_label, erase_audit = {}, []
    plate_resampling_applied = False
    default_fill = renderer.defaults.get("solid_fill")
    for label in plan["labels"]:
        entries = erase_entries(label)
        erase_by_label[label["label_id"]] = entries
        if not entries:
            issues.error("erase_region_missing", "label has neither erase_boxes nor old_bbox", label_id=label["label_id"])
        for raw, options in entries:
            box = bbox(raw, "erase box")
            clipped = clip_box(box, source.width, source.height)
            if clipped is None or clipped != int_bbox(box):
                issues.error("erase_outside_canvas", "erase box is outside/partially outside canvas; clipped for partial artifact",
                             label_id=label["label_id"], bbox=box)
            for region in protected:
                if intersection_area(box, region["bbox"]) > 0:
                    issues.error("erase_protected_intersection", f"erase intersects protected region {region['id']}",
                                 label_id=label["label_id"], protected_id=region["id"])
            use_plate = options.get("use_plate", plate is not None)
            fill_value = options.get("fill", label.get("solid_fill", default_fill))
            if not use_plate and fill_value is None:
                issues.error("background_fill_missing", "no plate or explicit solid fill; erase was not applied",
                             label_id=label["label_id"], bbox=box)
                continue
            local_mask = Image.new("L", source.size, 0)
            if clipped:
                ImageDraw.Draw(local_mask).rectangle((clipped[0], clipped[1], clipped[2] - 1, clipped[3] - 1), fill=255)
                if use_plate:
                    if plate is None:
                        issues.error("background_plate_missing", "erase requested plate but no plate exists",
                                     label_id=label["label_id"])
                    else:
                        cleaned.paste(plate, (0, 0), local_mask)
                        plate_resampling_applied = plate_resampling_applied or plate_metadata["resampled"]
                else:
                    cleaned.paste(rgba(fill_value, "solid_fill"), (0, 0), local_mask)
                erase_draw.rectangle((clipped[0], clipped[1], clipped[2] - 1, clipped[3] - 1), fill=255)
            erase_audit.append({"label_id": label["label_id"], "bbox": box, "clipped_bbox": clipped,
                                "method": "plate" if use_plate else "solid_fill",
                                "fill": fill_value if not use_plate else None})
    if plate_metadata:
        plate_metadata["resampling_applied_to_output"] = plate_resampling_applied
    if plate_resampling_applied:
        issues.warning("plate_resampled", "background plate resampling was applied inside erase masks; full-image identity proof is limited")
    # Lay out all labels before drawing any of them, so erasing cannot delete new text.
    rendered_labels = [renderer.render_label(label, source.size) for label in plan["labels"]]
    for i, left in enumerate(rendered_labels):
        for right in rendered_labels[i + 1:]:
            if left["ink_box"] and right["ink_box"] and intersection_area(left["ink_box"], right["ink_box"]) > 0:
                issues.error("label_ink_overlap", f"labels {left['label_id']} and {right['label_id']} have overlapping ink",
                             label_ids=[left["label_id"], right["label_id"]])
            if intersection_area(left["layout_box"], right["layout_box"]) > 0:
                issues.error("label_layout_overlap", f"layout boxes overlap: {left['label_id']} / {right['label_id']}",
                             label_ids=[left["label_id"], right["label_id"]])
    clearance_records = []
    for rendered in rendered_labels:
        actual = rendered["ink_box"] or rendered["paragraph_box"]
        if not actual:
            continue
        for region in protected:
            overlap = intersection_area(actual, region["bbox"]) > 0
            distance = box_distance(actual, region["bbox"])
            minimum = finite_number(region.get("min_clearance", renderer.defaults.get("protected_clearance", 0)),
                                    "protected min_clearance")
            clearance_records.append({"label_id": rendered["label_id"], "protected_id": region["id"],
                                      "kind": region["kind"], "overlap": overlap,
                                      "distance_px": distance, "minimum_clearance_px": minimum})
            if overlap:
                issues.error("text_protected_overlap", f"text overlaps protected region {region['id']}",
                             label_id=rendered["label_id"], protected_id=region["id"])
            elif distance < minimum:
                issues.error("protected_clearance", f"text is {distance:.3f}px from {region['id']}; {minimum}px required",
                             label_id=rendered["label_id"], protected_id=region["id"])
    final = cleaned.copy()
    change_mask = erase_mask.copy()
    mask_draw = ImageDraw.Draw(change_mask)
    for rendered in rendered_labels:
        for line in rendered["lines"]:
            line_image = next(item for item in rendered["selected"]["lines"]
                              if item["line_index"] == line["line_index"])["image"]
            x, y = line["bbox"][0], line["bbox"][1]
            composite_at(final, line_image, x, y)
            padded = clip_box(expand_box(line["bbox"], renderer.mask_padding), source.width, source.height)
            if padded:
                mask_draw.rectangle((padded[0], padded[1], padded[2] - 1, padded[3] - 1), fill=255)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    save_image = final.convert("RGB") if output_path.suffix.lower() in (".jpg", ".jpeg") else final
    save_image.save(output_path, "PNG" if output_path.suffix.lower() == ".png" else "JPEG", quality=95)
    with Image.open(output_path) as reopened:
        decoded_output = reopened.convert("RGBA")
    output_sha = sha256_file(output_path)
    if plan.get("output_sha256") not in (None, output_sha):
        issues.error("output_hash_mismatch", "output_sha256 does not match the newly rendered file")
    mask_array = np.asarray(change_mask)
    non_target, raw_difference, outside = non_target_analysis(source, decoded_output, mask_array,
                                                              output_path, plate_resampling_applied, work)
    if outside.any():
        if output_path.suffix.lower() in (".jpg", ".jpeg"):
            issues.warning("jpeg_outside_differences", f"JPEG changed {int(outside.sum())} pixels outside the mask; see numeric evidence")
        else:
            issues.error("outside_mask_difference", f"{int(outside.sum())} pixels outside the predeclared mask changed")
    change_mask.save(work / "change-mask.png", "PNG")
    # Diagnostic rasters are process evidence, not additional language deliverables.
    visible_difference = np.clip(raw_difference.max(axis=2).astype(np.int32) * 4, 0, 255).astype(np.uint8)
    diff_rgb = np.stack([visible_difference, visible_difference // 4, visible_difference // 4], axis=2)
    Image.fromarray(diff_rgb, "RGB").save(work / "diff.png", "PNG")
    crop_records, sheet_path, debug_path = save_debug_and_crops(source, decoded_output, rendered_labels, protected,
                                                                 erase_by_label, work)
    svg_metadata = None
    preview_metadata = None
    if svg_path:
        background_path = create_svg(plan, rendered_labels, cleaned, svg_path, output_dir)
        svg_metadata = {"path": str(svg_path), "sha256": sha256_file(svg_path),
                        "editable_scope": "labels/background raster", "background": str(background_path),
                        "background_sha256": sha256_file(background_path),
                        "text_model": "one real SVG text element per logical run; tspans preserve resolved fonts/positions"}
        check_path = preview_path or (work / f"{svg_path.stem}.svg-check.png")
        source_used, svg_check = render_svg_preview(svg_path, check_path, decoded_output, issues)
        svg_metadata["render_check"] = svg_check
        if preview_path:
            preview_metadata = {"path": str(preview_path), "source": source_used,
                                "sha256": sha256_file(preview_path)}
    elif preview_path:
        save_preview_image(decoded_output, preview_path)
        preview_metadata = {"path": str(preview_path), "source": "deterministic_bitmap",
                            "sha256": sha256_file(preview_path)}
    unexpected_images = check_output_image_closure(output_dir, output_path, svg_path, preview_path, issues)
    change_records = []
    label_audits = []
    for label, rendered in zip(plan["labels"], rendered_labels):
        text_lines = [{"text": line["text"], "language": line.get("language"),
                       "runs_concatenation_equals_line": True} for line in label["lines"]]
        joiner = label.get("layout_joiner", "")
        change = {"label_id": label["label_id"], "object": label["object"],
                  "original_text": label["original_text"], "target_text": label["target_text"],
                  "language_version": label.get("language_version", plan["language_version"]),
                  "erase_boxes": [item[0] for item in erase_by_label[label["label_id"]]],
                  "layout_box": rendered["layout_box"], "actual_ink_bbox": rendered["ink_box"],
                  "font_size": rendered["font_size"]}
        change_records.append(change)
        label_audits.append({
            "label_id": label["label_id"], "object": label["object"],
            "language_version": change["language_version"], "target_text": label["target_text"],
            "targets": copy.deepcopy(label.get("targets", {})),
            "target_sources": copy.deepcopy(label.get("target_sources", {})),
            "layout_joiner": joiner, "text_conservation": {"lines": text_lines, "joined_equals_target": True,
                                  "normalization_performed": False, "translation_performed": False},
            "font_size_requested": label.get("size", renderer.defaults.get("size", 24)),
            "font_size_used": rendered["font_size"], "fitted_without_overflow": not rendered["overflow"],
            "canvas_overflow": rendered["canvas_overflow"], "layout_box": rendered["layout_box"],
            "paragraph_bbox": rendered["paragraph_box"], "ink_bbox": rendered["ink_box"],
            "lines": rendered["lines"], "fonts": rendered["font_records"],
            "fallback_used": rendered["fallback_used"], "missing_glyphs": rendered["missing_glyphs"],
        })
    sources = [{"kind": "source_image", "path": str(source_path), "sha256": source_sha},
               {"kind": "case_json", "path": str((input_dir / "case.json").resolve()),
                "sha256": sha256_file(input_dir / "case.json")}]
    if (input_dir / "task.md").is_file():
        sources.append({"kind": "task_md", "path": str((input_dir / "task.md").resolve()),
                        "sha256": sha256_file(input_dir / "task.md")})
    if plate_metadata:
        sources.append({"kind": "background_plate", **copy.deepcopy(plate_metadata)})
    sources.append({"kind": "edit_plan", "path": str(plan_path.resolve()), "sha256": sha256_file(plan_path)})
    audit = {
        "schema_version": SCHEMA_VERSION, "case_id": case_id, "created_at": utc_now(),
        "status": "needs_review", "technical_status": "pass" if not issues.errors else "needs_review",
        "language_version": plan["language_version"], "language_version_raw": plan["language_version_raw"],
        "language_version_source": plan["language_version_source"],
        "language_order": copy.deepcopy(plan.get("language_order")),
        "source": {"path": str(source_path), "sha256": source_sha, "format": source_format,
                   "width": source.width, "height": source.height},
        "output": {"path": str(output_path), "sha256": output_sha,
                   "format": "PNG" if output_path.suffix.lower() == ".png" else "JPEG",
                   "expected_sha256": plan.get("output_sha256")},
        "sources": sources, "background_plate": plate_metadata,
        "protected_regions": copy.deepcopy(protected), "erase_operations": erase_audit,
        "unexpected_image_artifacts": unexpected_images,
        "labels": label_audits, "protected_clearances": clearance_records,
        "non_target": non_target, "label_crops": crop_records,
        "change_records": change_records, "editable_svg": svg_metadata, "preview_image": preview_metadata,
        "artifacts": {"change_mask": str(work / "change-mask.png"), "diff": str(work / "diff.png"),
                      "before_after_labels": str(sheet_path), "layout_debug": str(debug_path)},
        "errors": issues.errors, "warnings": issues.warnings,
        "visual_review": {"status": "pending", "old_text_ghosting": "pending",
                          "arrow_and_graphic_occlusion": "pending", "language_and_text_appearance": "pending",
                          "note": "Automated geometry/cmap/diff checks cannot establish visual correctness or absence of old lettering."},
        "limitations": ["No OCR is used.", "No translation or Unicode normalization is performed.",
                        "Contact sheets and debug images are evidence, not independent visual review.",
                        "SVG font availability/rendering may differ; absence of a renderer is explicitly unchecked."],
    }
    write_json(output_dir / "label-audit.json", audit)
    # Re-write provisional result so paths/uncertainty are current, while status stays needs_review.
    context = result_context(case_id, output_path, output_dir, "needs_review", audit, svg_path, preview_path)
    result_issues = Issues()
    result = construct_result(case.get("output_contract"), plan.get("result_values", {}),
                              case_id, context, result_issues)
    if result_issues.errors:
        audit["errors"].extend(item for item in result_issues.errors if item not in audit["errors"])
        audit["technical_status"] = "needs_review"
        write_json(output_dir / "label-audit.json", audit)
        context = result_context(case_id, output_path, output_dir, "needs_review", audit, svg_path, preview_path)
        result = construct_result(case.get("output_contract"), plan.get("result_values", {}),
                                  case_id, context, Issues())
    write_json(output_dir / "result.json", result)
    write_json(work / "render-state.json", {"case_id": case_id, "status": "needs_review",
                                            "output_image": str(output_path), "label_audit": str(output_dir / "label-audit.json"),
                                            "technical_status": audit["technical_status"], "finished_at": utc_now()})
    return 0


# ---------------------------------------------------------------------------
# Independent review merge and final contract closure
# ---------------------------------------------------------------------------


def review_passes(review, label_ids, case_id, issues):
    if not isinstance(review, dict):
        issues.error("review_type", "visual review must be a JSON object")
        return False, False
    if review.get("case_id") != case_id:
        issues.error("review_case_mismatch", "review case_id differs from case.json")
    if not isinstance(review.get("reviewer"), str) or not review.get("reviewer"):
        issues.error("reviewer_missing", "review must identify a human/independent reviewer")
    if review.get("independent") is not True:
        issues.error("review_independence", "review.independent must be true; renderer self-review is insufficient")
    if review.get("method") != "direct_visual_image_review":
        issues.error("review_method", "review.method must be direct_visual_image_review; OCR-only or manifest-only review cannot pass")
    status = review.get("status")
    if status not in ("pass", "fail", "needs_review"):
        issues.error("review_status", "review.status must be pass/fail/needs_review")
    checks = review.get("checks")
    if not isinstance(checks, dict):
        issues.error("review_checks_missing", "review.checks must be an object")
        checks = {}
    for name in VISUAL_CHECKS:
        if checks.get(name) not in ("pass", "fail", "needs_review"):
            issues.error("review_check_missing", f"check {name} must explicitly be pass/fail/needs_review")
    reviewed_labels = review.get("labels")
    if not isinstance(reviewed_labels, list):
        issues.error("review_labels_missing", "review.labels must review every label")
        reviewed_labels = []
    by_id = {}
    for item in reviewed_labels:
        if isinstance(item, dict) and isinstance(item.get("label_id"), str):
            by_id[item["label_id"]] = item
    for label_id in label_ids:
        if label_id not in by_id or by_id[label_id].get("status") not in ("pass", "fail", "needs_review"):
            issues.error("review_label_missing", f"label {label_id} lacks an explicit visual status", label_id=label_id)
    explicit_pass = (status == "pass" and review.get("independent") is True
                     and review.get("method") == "direct_visual_image_review"
                     and all(checks.get(name) == "pass" for name in VISUAL_CHECKS)
                     and all(by_id.get(label_id, {}).get("status") == "pass" for label_id in label_ids))
    return explicit_pass, status == "fail" or any(checks.get(name) == "fail" for name in VISUAL_CHECKS) or any(
        by_id.get(label_id, {}).get("status") == "fail" for label_id in label_ids)


def command_finalize(args) -> int:
    input_dir, work, output_dir = Path(args.input_dir), Path(args.work), Path(args.output_dir)
    case, case_id = read_case(input_dir)
    plan = load_json(Path(args.plan))
    validate_plan(plan, case_id)
    audit_path = output_dir / "label-audit.json"
    audit = load_json(audit_path)
    if not isinstance(audit, dict) or audit.get("case_id") != case_id:
        raise LabelGuardError("label-audit.json is absent or belongs to another case")
    issues = Issues()
    verify_source_binding(plan, case, input_dir, issues)
    issues.errors = copy.deepcopy(audit.get("errors", [])) + issues.errors
    issues.warnings = copy.deepcopy(audit.get("warnings", []))
    issues._seen = set(json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
                       for item in issues.errors)
    output_path = Path(audit["output"]["path"])
    if not output_path.is_file():
        issues.error("output_missing", "rendered output image is missing")
    else:
        actual_sha = sha256_file(output_path)
        if actual_sha != audit["output"].get("sha256"):
            issues.error("output_changed_after_render", "output hash differs from render audit; re-render or review the new artifact")
    svg_path = Path(audit["editable_svg"]["path"]) if audit.get("editable_svg") else None
    preview_path = Path(audit["preview_image"]["path"]) if audit.get("preview_image") else None
    check_output_image_closure(output_dir, output_path, svg_path, preview_path, issues)
    for key, value in audit.get("artifacts", {}).items():
        if not Path(value).is_file():
            issues.error("evidence_missing", f"audit artifact {key} is missing")
    review = None
    explicit_pass, explicit_fail = False, False
    if args.review:
        review = load_json(Path(args.review))
        explicit_pass, explicit_fail = review_passes(review, [item["label_id"] for item in audit["labels"]], case_id, issues)
        audit["visual_review"] = copy.deepcopy(review)
        audit["visual_review"]["merged_at"] = utc_now()
    else:
        issues.warning("review_not_supplied", "finalize has no independent visual review; status cannot be pass")
        audit["visual_review"] = {"status": "pending", "note": "no review supplied"}
    if explicit_fail:
        status = "fail"
    elif not issues.errors and explicit_pass:
        status = "pass"
    else:
        status = "needs_review"
    context = result_context(case_id, output_path, output_dir, status, audit, svg_path, preview_path)
    result_issues = Issues()
    result = construct_result(case.get("output_contract"), plan.get("result_values", {}),
                              case_id, context, result_issues)
    if status == "pass" and result_issues.errors:
        status = "needs_review"
        context = result_context(case_id, output_path, output_dir, status, audit, svg_path, preview_path)
        result_issues = Issues()
        result = construct_result(case.get("output_contract"), plan.get("result_values", {}),
                                  case_id, context, result_issues)
    for item in result_issues.errors:
        issues.error(item["code"], item["message"], **{key: value for key, value in item.items()
                                                       if key not in ("code", "message")})
    for item in result_issues.warnings:
        issues.warning(item["code"], item["message"], **{key: value for key, value in item.items()
                                                         if key not in ("code", "message")})
    if status == "pass" and issues.errors:
        # Covers contract errors found during materialization.
        status = "needs_review"
        context = result_context(case_id, output_path, output_dir, status, audit, svg_path, preview_path)
        result = construct_result(case.get("output_contract"), plan.get("result_values", {}),
                                  case_id, context, Issues())
    audit["status"] = status
    audit["technical_status"] = "pass" if not issues.errors else "needs_review"
    audit["errors"], audit["warnings"] = issues.errors, issues.warnings
    audit["finalized_at"] = utc_now()
    write_json(audit_path, audit)
    # Placeholders such as @uncertainty must reflect the final audit, not the pre-finalization copy.
    context = result_context(case_id, output_path, output_dir, status, audit, svg_path, preview_path)
    final_issues = Issues()
    result = construct_result(case.get("output_contract"), plan.get("result_values", {}),
                              case_id, context, final_issues)
    if final_issues.errors:
        for item in final_issues.errors:
            issues.error(item["code"], item["message"], **{key: value for key, value in item.items()
                                                           if key not in ("code", "message")})
        if status == "pass":
            status = "needs_review"
        audit["status"] = status
        audit["technical_status"] = "needs_review"
        audit["errors"] = issues.errors
        write_json(audit_path, audit)
        context = result_context(case_id, output_path, output_dir, status, audit, svg_path, preview_path)
        result = construct_result(case.get("output_contract"), plan.get("result_values", {}),
                                  case_id, context, Issues())
    write_json(output_dir / "result.json", result)
    write_json(work / "finalize-state.json", {"case_id": case_id, "status": status,
                                              "technical_status": audit["technical_status"],
                                              "review_explicit_pass": explicit_pass,
                                              "result": str(output_dir / "result.json"), "finished_at": utc_now()})
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description="Deterministic scientific label editor with independent visual-review gating")
    subparsers = parser.add_subparsers(dest="command", required=True)
    inspect_parser = subparsers.add_parser("inspect", help="inventory case/input images without language inference")
    inspect_parser.add_argument("--input-dir", default="/input")
    inspect_parser.add_argument("--work", default="/app/work")
    inspect_parser.set_defaults(function=command_inspect)
    for name, function in (("render", command_render), ("finalize", command_finalize)):
        subparser = subparsers.add_parser(name, help=f"{name} a canonical edit plan")
        subparser.add_argument("--plan", required=True)
        subparser.add_argument("--input-dir", default="/input")
        subparser.add_argument("--work", default="/app/work")
        subparser.add_argument("--output-dir", default="/app/output")
        if name == "finalize":
            subparser.add_argument("--review", help="human/independent visual-review JSON")
        subparser.set_defaults(function=function)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.function(args)
    except LabelGuardError as exc:
        print(f"labelguard: {exc}", file=sys.stderr)
        return 3
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"labelguard: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:
        print(f"labelguard: unexpected {type(exc).__name__}: {exc}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
