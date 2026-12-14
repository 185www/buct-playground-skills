#!/usr/bin/env python3
"""Shared deterministic utilities; standard library except optional YAML/XLSX readers."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from pathlib import Path
from typing import Any

MISSING_CATEGORIES = {
    "not_measured",
    "below_detection_limit",
    "entry_missing",
    "invalid_source",
    "not_applicable",
    "unclassified_missing",
}
CATEGORY_ALIASES = {
    "not measured": "not_measured",
    "not_measured": "not_measured",
    "unmeasured": "not_measured",
    "below_detection": "below_detection_limit",
    "below_detection_limit": "below_detection_limit",
    "below_lod": "below_detection_limit",
    "lod": "below_detection_limit",
    "entry_missing": "entry_missing",
    "transcription_missing": "entry_missing",
    "missing": "entry_missing",
    "invalid": "invalid_source",
    "invalid_source": "invalid_source",
    "invalid_source_value": "invalid_source",
    "not_applicable": "not_applicable",
    "unclassified": "unclassified_missing",
    "unclassified_missing": "unclassified_missing",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass
        raise


def json_default(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return decimal_text(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def atomic_json(path: Path, value: Any) -> None:
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False, default=json_default) + "\n")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_structured(path: Path) -> Any:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return load_json(path)
    if suffix in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore
        except ImportError as exc:
            raise RuntimeError("YAML input requires PyYAML; transcribe the actual rules to agent_rules.json with source locators") from exc
        return yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    raise ValueError(f"Unsupported structured rule format: {path.name}")


def parse_decimal(value: Any) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise InvalidOperation("not a decimal")
    text = str(value).strip()
    if not text:
        raise InvalidOperation("empty")
    if text.lower() in ("nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"):
        raise InvalidOperation("non-finite")
    return Decimal(text)


def decimal_text(value: Decimal) -> str:
    """Fixed-point output without binary floats, rounding, or significant-digit policy."""
    return format(value, "f")


def finite_decimal_division(numerator: Decimal, denominator: Decimal) -> Decimal | None:
    """Exact decimal quotient, or None when its decimal expansion is non-terminating."""
    if denominator == 0:
        return None
    value = Fraction(numerator) / Fraction(denominator)
    denominator_int = value.denominator
    twos = fives = 0
    while denominator_int % 2 == 0:
        denominator_int //= 2
        twos += 1
    while denominator_int % 5 == 0:
        denominator_int //= 5
        fives += 1
    if denominator_int != 1:
        return None
    scale = max(twos, fives)
    coefficient = value.numerator * (2 ** (scale - twos)) * (5 ** (scale - fives))
    sign = 1 if coefficient < 0 else 0
    digits = tuple(int(item) for item in str(abs(coefficient)))
    return Decimal((sign, digits, -scale))


def exact_affine(value: Decimal, factor: Decimal, offset: Decimal) -> Decimal:
    """Compute value*factor+offset without binary floats or context rounding."""
    digits_needed = max(28, len(value.as_tuple().digits) + len(factor.as_tuple().digits) + 2)
    with localcontext() as context:
        context.prec = digits_needed
        product = value * factor
    if offset == 0:
        return product
    if product == 0:
        return offset
    min_exponent = min(product.as_tuple().exponent, offset.as_tuple().exponent)
    precision = max(28, max(product.adjusted(), offset.adjusted()) - min_exponent + 3)
    with localcontext() as context:
        context.prec = precision
        return product + offset


def normalize_category(value: Any) -> str:
    key = str(value).strip().lower().replace("-", "_")
    return CATEGORY_ALIASES.get(key, CATEGORY_ALIASES.get(key.replace("_", " "), key))


def normalize_unit(unit: Any) -> str:
    text = str(unit or "").strip()
    text = text.replace("μ", "u").replace("µ", "u").replace("﹣", "-").replace("−", "-")
    text = text.replace("·", "*").replace(" ", "").replace("^", "")
    return text.lower()


def _unit_registry() -> dict[str, tuple[str, Decimal]]:
    registry: dict[str, tuple[str, Decimal]] = {}
    mass = {
        "g": Decimal("1"), "kg": Decimal("1000"), "mg": Decimal("0.001"),
        "ug": Decimal("0.000001"), "ng": Decimal("0.000000001"), "pg": Decimal("0.000000000001"),
    }
    volume = {"l": Decimal("1"), "dl": Decimal("0.1"), "ml": Decimal("0.001"), "ul": Decimal("0.000001")}
    amount = {"mol": Decimal("1"), "mmol": Decimal("0.001"), "umol": Decimal("0.000001"), "nmol": Decimal("0.000000001")}
    for numerator, denominator, dimension in ((mass, volume, "mass/volume"), (amount, volume, "amount/volume")):
        for left, left_factor in numerator.items():
            for right, right_factor in denominator.items():
                factor = left_factor / right_factor
                for key in (f"{left}/{right}", f"{left}*{right}-1", f"{left}{right}-1"):
                    registry[key] = (dimension, factor)
    registry.update({"1": ("dimensionless", Decimal("1")), "": ("dimensionless", Decimal("1"))})
    return registry


UNIT_REGISTRY = _unit_registry()


def _explicit_conversion(rule: dict[str, Any], source_unit: str, target_unit: str) -> dict[str, Any] | None:
    conversions = rule.get("conversions", [])
    if isinstance(conversions, dict):
        conversions = [dict(value, conversion_id=key) if isinstance(value, dict) else {"conversion_id": key, "factor": value}
                       for key, value in conversions.items()]
    candidates = list(conversions) if isinstance(conversions, list) else []
    if "conversion_factor" in rule or "factor" in rule:
        candidates.append(rule)
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        from_unit = candidate.get("from_unit", candidate.get("source_unit"))
        to_unit = candidate.get("to_unit", candidate.get("target_unit"))
        factor_value = candidate.get("factor", candidate.get("conversion_factor", candidate.get("multiplier")))
        if factor_value is None:
            continue
        try:
            factor = parse_decimal(factor_value)
            offset = parse_decimal(candidate.get("offset", "0"))
        except (InvalidOperation, ValueError):
            continue
        if factor == 0:
            continue
        direct = from_unit is not None and normalize_unit(from_unit) == normalize_unit(source_unit) and normalize_unit(to_unit) == normalize_unit(target_unit)
        reverse = candidate.get("allow_reverse", True) and from_unit is not None and normalize_unit(from_unit) == normalize_unit(target_unit) and normalize_unit(to_unit) == normalize_unit(source_unit)
        unspecified = from_unit is None and to_unit is None
        if not (direct or reverse or unspecified):
            continue
        declared_dimension = candidate.get("dimension")
        source_info = UNIT_REGISTRY.get(normalize_unit(source_unit))
        target_info = UNIT_REGISTRY.get(normalize_unit(target_unit))
        if declared_dimension:
            if source_info and source_info[0] != declared_dimension:
                continue
            if target_info and target_info[0] != declared_dimension:
                continue
            dimension = declared_dimension
        elif source_info and target_info and source_info[0] == target_info[0]:
            dimension = source_info[0]
        elif source_info or target_info:
            continue
        else:
            # Unknown dimensions need an explicit declaration; a bare factor is not enough.
            continue
        if reverse:
            reciprocal = finite_decimal_division(Decimal(1), factor)
            if reciprocal is None:
                continue
            reverse_offset = exact_affine(offset, reciprocal, Decimal("0")).copy_negate()
            factor, offset = reciprocal, reverse_offset
        return {
            "factor": factor,
            "offset": offset,
            "dimension": dimension,
            "direction": "reverse" if reverse else "forward",
            "rule_id": str(candidate.get("conversion_id", candidate.get("rule_id", "explicit_conversion"))),
            "basis": "explicit_rule_with_dimension_check",
        }
    return None


def conversion_for(rule: dict[str, Any], source_unit: Any, target_unit: Any) -> dict[str, Any] | None:
    if source_unit is None or target_unit is None:
        return None
    source_text, target_text = str(source_unit).strip(), str(target_unit).strip()
    if not source_text or not target_text:
        return None
    if normalize_unit(source_text) == normalize_unit(target_text):
        source_info = UNIT_REGISTRY.get(normalize_unit(source_text))
        return {"factor": Decimal("1"), "offset": Decimal("0"), "dimension": source_info[0] if source_info else rule.get("dimension", "declared_same_unit"),
                "direction": "identity", "rule_id": "same_unit", "basis": "normalized_unit_identity"}
    explicit = _explicit_conversion(rule, source_text, target_text)
    source_info = UNIT_REGISTRY.get(normalize_unit(source_text))
    target_info = UNIT_REGISTRY.get(normalize_unit(target_text))
    standard_factor = None
    if source_info and target_info and source_info[0] == target_info[0]:
        standard_factor = finite_decimal_division(source_info[1], target_info[1])
    if explicit:
        if standard_factor is not None and (explicit["factor"] != standard_factor or explicit["offset"] != 0):
            return None  # explicit rule conflicts with the registered exact SI relationship
        return explicit
    if standard_factor is not None:
        return {
            "factor": standard_factor, "offset": Decimal("0"), "dimension": source_info[0],
            "direction": "forward", "rule_id": "si_exact_ratio", "basis": "exact_SI_unit_ratio_after_dimension_check",
        }
    return None


def schema_types(schema: dict[str, Any]) -> list[str]:
    value = schema.get("type")
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value]
    return []


def valid_json_type(value: Any, schema: dict[str, Any]) -> bool:
    types = schema_types(schema)
    if not types:
        return True
    for kind in types:
        if kind == "null" and value is None:
            return True
        if kind == "string" and isinstance(value, str):
            return True
        if kind == "boolean" and isinstance(value, bool):
            return True
        if kind == "integer" and isinstance(value, int) and not isinstance(value, bool):
            return True
        if kind == "number" and isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
            return True
        if kind == "array" and isinstance(value, list):
            return True
        if kind == "object" and isinstance(value, dict):
            return True
    return False


def safe_relative(root: Path, value: Any) -> Path:
    candidate = Path(str(value))
    if candidate.is_absolute():
        resolved = candidate.resolve()
    else:
        resolved = (root / candidate).resolve()
    root_resolved = root.resolve()
    if resolved != root_resolved and root_resolved not in resolved.parents:
        raise ValueError(f"Path escapes input root: {value}")
    return resolved


def compact_id(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", text)[:80]
