#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent source-coverage inventory and storyboard pagination checks.

The inventory is deliberately read from a separate, hash-bound JSON file.  Its
entries are source evidence, not a list regenerated from the slide deck.  The
storyboard must account for every entry exactly once as either a visible
adoption or a scoped deferral.  Only core entries are mandatory on slides;
selective entries may be deferred with an explicit reason and impact.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import unicodedata


COVERAGE_KINDS = {"primary_experiment", "ablation", "model_variant", "method_component"}
REQUIREMENTS = {"core", "selective"}
DEFER_REASONS = {
    "time_budget", "audience_relevance", "redundant_with_adopted",
    "not_central_to_research_question", "source_unreadable", "other",
}
CLASSIFICATIONS = {
    "paper_method", "paper_result", "other_work", "schematic",
    "limitation", "metadata", "unreported",
}
TOPICS = {"problem", "method", "result", "comparison", "limitation"}


class CoverageError(Exception):
    """The independent inventory or its pagination plan is malformed."""


def normalize_text(value):
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).split())


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def safe_id(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]{0,127}", value) is not None


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_object(path, label):
    try:
        with Path(path).open("r", encoding="utf-8") as handle:
            value = json.load(handle)
    except Exception as exc:
        raise CoverageError("cannot read %s %s: %s: %s" % (label, path, type(exc).__name__, exc)) from exc
    if not isinstance(value, dict):
        raise CoverageError("%s must be a JSON object" % label)
    return value


def _validate_scope_terms(item):
    terms = item.get("scope_terms", [])
    if not isinstance(terms, list) or any(not nonempty(term) for term in terms):
        raise CoverageError("%s scope_terms must be an array of non-empty visible labels" % item["coverage_id"])
    normalized = [normalize_text(term).casefold() for term in terms]
    if len(normalized) != len(set(normalized)):
        raise CoverageError("%s has duplicate scope_terms" % item["coverage_id"])


def _validate_direct_comparison(item):
    """Declare the visible evidence needed by a core quantitative ablation."""
    if item.get("kind") != "ablation":
        return
    form = item.get("evidence_form")
    if form not in {"quantitative", "qualitative"}:
        raise CoverageError("%s ablation needs evidence_form=quantitative or qualitative" % item["coverage_id"])
    if item.get("requirement") != "core" or form != "quantitative":
        return
    comparison = item.get("direct_comparison")
    if not isinstance(comparison, dict):
        raise CoverageError("%s core quantitative ablation needs direct_comparison" % item["coverage_id"])
    for field in ("metric", "reference_value", "treatment_value"):
        if not nonempty(comparison.get(field)):
            raise CoverageError("%s direct_comparison needs non-empty %s" % (item["coverage_id"], field))
    conditions = comparison.get("condition_terms")
    if not isinstance(conditions, list) or not conditions or any(not nonempty(term) for term in conditions):
        raise CoverageError("%s direct_comparison needs non-empty condition_terms including the actual split/conditions" % item["coverage_id"])
    normalized = [normalize_text(term).casefold() for term in conditions]
    if len(normalized) != len(set(normalized)):
        raise CoverageError("%s direct_comparison has duplicate condition_terms" % item["coverage_id"])


def load_source_coverage(sb, storyboard_path, case):
    """Load and validate the independent denominator before checking page use."""
    declaration = sb.get("source_coverage")
    if not isinstance(declaration, dict):
        raise CoverageError("storyboard source_coverage needs path and sha256")
    if not nonempty(declaration.get("path")) or not re.fullmatch(r"[0-9a-fA-F]{64}", str(declaration.get("sha256", ""))):
        raise CoverageError("storyboard source_coverage needs path and a 64-hex sha256")
    storyboard_path = Path(storyboard_path).resolve()
    raw_path = Path(declaration["path"])
    path = raw_path.resolve() if raw_path.is_absolute() else (storyboard_path.parent / raw_path).resolve()
    if path == storyboard_path:
        raise CoverageError("source_coverage must be independent of the storyboard file")
    if not path.is_file():
        raise CoverageError("independent source coverage file not found: %s" % path)
    actual_hash = file_sha256(path)
    if actual_hash.lower() != declaration["sha256"].lower():
        raise CoverageError("source_coverage hash mismatch: declared %s, actual %s" % (declaration["sha256"], actual_hash))
    document = read_object(path, "independent source coverage")
    if document.get("schema_version") != "1.0":
        raise CoverageError("source coverage schema_version must be 1.0")
    if document.get("case_id") != sb.get("case_id"):
        raise CoverageError("source coverage case_id differs from storyboard case_id")
    if isinstance(case, dict) and case.get("case_id") not in (None, document.get("case_id")):
        raise CoverageError("source coverage case_id differs from case.json")
    scope = document.get("search_scope")
    if not isinstance(scope, dict) or not nonempty(scope.get("method")) or not nonempty(scope.get("sources_reviewed")):
        raise CoverageError("source coverage search_scope needs method and sources_reviewed")
    items = document.get("items")
    if not isinstance(items, list) or not items:
        raise CoverageError("independent source coverage items must be a non-empty array")
    coverage_ids, evidence_ids = set(), set(sb.get("evidence_inventory", []) and [
        entry.get("evidence_id") for entry in sb["evidence_inventory"] if isinstance(entry, dict)
    ])
    present_kinds = set()
    for index, item in enumerate(items):
        label = "source coverage items[%d]" % index
        if not isinstance(item, dict) or not safe_id(item.get("coverage_id")) or not safe_id(item.get("evidence_id")):
            raise CoverageError("%s needs safe coverage_id and evidence_id" % label)
        if item["coverage_id"] in coverage_ids or item["evidence_id"] in evidence_ids:
            raise CoverageError("%s has a duplicate coverage_id or evidence_id" % label)
        coverage_ids.add(item["coverage_id"])
        evidence_ids.add(item["evidence_id"])
        if item.get("kind") not in COVERAGE_KINDS or item.get("requirement") not in REQUIREMENTS:
            raise CoverageError("%s has invalid kind or requirement" % item["coverage_id"])
        present_kinds.add(item["kind"])
        if not nonempty(item.get("label")):
            raise CoverageError("%s needs a source-derived label" % item["coverage_id"])
        if item.get("source_id") not in sb["sources"]:
            raise CoverageError("%s references an unknown source_id" % item["coverage_id"])
        if item.get("classification") not in CLASSIFICATIONS or item.get("topic") not in TOPICS:
            raise CoverageError("%s has invalid evidence classification or topic" % item["coverage_id"])
        if item["classification"] != "unreported" and not nonempty(item.get("quote")):
            raise CoverageError("%s needs a minimal exact source quote" % item["coverage_id"])
        if len(str(item.get("quote", ""))) > 1200:
            raise CoverageError("%s quote exceeds 1200 characters" % item["coverage_id"])
        if item.get("pdf_page") is not None and (isinstance(item["pdf_page"], bool) or not isinstance(item["pdf_page"], int) or item["pdf_page"] < 1):
            raise CoverageError("%s pdf_page must be one-based and positive" % item["coverage_id"])
        _validate_scope_terms(item)
        _validate_direct_comparison(item)
        asset = item.get("source_asset")
        if not isinstance(asset, dict) or not nonempty(asset.get("kind")) or not nonempty(asset.get("locator")):
            raise CoverageError("%s needs source_asset.kind and source_asset.locator" % item["coverage_id"])
        if asset.get("source_id") != item["source_id"]:
            raise CoverageError("%s source_asset must use the evidence source_id" % item["coverage_id"])
        for field in ("pdf_page", "xml_path", "figure", "table", "section"):
            if field in asset and asset.get(field) != item.get(field):
                raise CoverageError("%s source_asset %s differs from its evidence locator" % (item["coverage_id"], field))
    absent = document.get("absent_category_rationale", {})
    if not isinstance(absent, dict):
        raise CoverageError("absent_category_rationale must be an object")
    for kind in COVERAGE_KINDS - present_kinds:
        if not nonempty(absent.get(kind)):
            raise CoverageError("missing coverage kind %s needs an explicit full-source absence rationale" % kind)
    for kind in present_kinds:
        if kind in absent:
            raise CoverageError("present coverage kind %s cannot also have an absence rationale" % kind)
    return {
        "path": path, "sha256": actual_hash, "document": document,
        "items": items, "by_id": {item["coverage_id"]: item for item in items},
    }


def _content_records(slide):
    records = {
        "title": {"text": slide.get("title", ""), "evidence_ids": slide.get("title_evidence_ids", [])},
        "claim": {"text": slide.get("claim", ""), "evidence_ids": slide.get("claim_evidence_ids", [])},
    }
    for item in slide.get("items", []):
        records[item["item_id"]] = {"text": item.get("text", ""), "evidence_ids": item.get("evidence_ids", [])}
    for visual in slide.get("visuals", []):
        text = [visual.get("caption", ""), visual.get("text", "")]
        text.extend(str(column) for column in visual.get("columns", []))
        for row in visual.get("rows", []):
            values = row if isinstance(row, list) else [row.get(column, "") for column in visual.get("columns", [])]
            text.extend(str(value) for value in values)
        refs = list(visual.get("evidence_ids", []))
        for row_refs in visual.get("row_evidence_ids", []):
            refs.extend(row_refs)
        records[visual["visual_id"]] = {"text": "\n".join(text), "evidence_ids": refs}
    return records


def term_visible(term, text):
    """Match a visible label without counting substrings such as base in based."""
    normalized_term = normalize_text(term).casefold()
    normalized_text = normalize_text(text).casefold()
    if not normalized_term:
        return False
    left = r"(?<![\w])" if normalized_term[0].isalnum() or normalized_term[0] == "_" else ""
    right = r"(?![\w])" if normalized_term[-1].isalnum() or normalized_term[-1] == "_" else ""
    return re.search(left + re.escape(normalized_term) + right, normalized_text) is not None


def validate_coverage_plan(sb, coverage, resolver, issues):
    """Require one decision per independent item and visible evidence binding."""
    planned = {}
    for slide in sb.get("slides", []):
        slide_id = slide.get("slide_id")
        adoptions = slide.get("coverage_adoptions")
        if not isinstance(adoptions, list):
            issues.error("coverage.plan_missing", "%s coverage_adoptions must be an array (empty is allowed)" % slide_id, slide_id=slide_id)
            continue
        records = _content_records(slide)
        seen_on_slide = set()
        for adoption in adoptions:
            if not isinstance(adoption, dict) or not safe_id(adoption.get("coverage_id")):
                issues.error("coverage.adoption_invalid", "%s has a malformed coverage adoption" % slide_id, slide_id=slide_id)
                continue
            coverage_id = adoption["coverage_id"]
            item = coverage["by_id"].get(coverage_id)
            if item is None:
                issues.error("coverage.unknown_id", "%s adopts unknown coverage item %s" % (slide_id, coverage_id), slide_id=slide_id, coverage_id=coverage_id)
                continue
            if coverage_id in planned or coverage_id in seen_on_slide:
                issues.error("coverage.duplicate_decision", "%s is adopted more than once" % coverage_id, slide_id=slide_id, coverage_id=coverage_id)
                continue
            seen_on_slide.add(coverage_id)
            planned[coverage_id] = ("adopt", slide_id)
            content_ids = adoption.get("content_ids")
            if not isinstance(content_ids, list) or not content_ids or any(not isinstance(ref, str) for ref in content_ids):
                issues.error("coverage.visible_binding_missing", "%s adoption needs non-empty content_ids" % coverage_id, slide_id=slide_id, coverage_id=coverage_id)
                continue
            if len(content_ids) != len(set(content_ids)):
                issues.error("coverage.duplicate_content_binding", "%s adoption repeats a content_id" % coverage_id, slide_id=slide_id, coverage_id=coverage_id)
            declared_terms = adoption.get("visible_scope_terms")
            required_terms = item.get("scope_terms", [])
            if not isinstance(declared_terms, list) or any(not nonempty(term) for term in declared_terms):
                issues.error("coverage.visible_scope_invalid", "%s visible_scope_terms must be an array" % coverage_id, slide_id=slide_id, coverage_id=coverage_id)
                continue
            if {normalize_text(term).casefold() for term in declared_terms} != {normalize_text(term).casefold() for term in required_terms}:
                issues.error("coverage.visible_scope_declaration", "%s visible_scope_terms must equal the independent evidence scope_terms" % coverage_id, slide_id=slide_id, coverage_id=coverage_id)
            for content_id in content_ids:
                record = records.get(content_id)
                if record is None or content_id == "claim" and not nonempty(record.get("text")):
                    issues.error("coverage.unknown_content", "%s adoption references missing/empty visible content %s" % (coverage_id, content_id), slide_id=slide_id, coverage_id=coverage_id, item_id=content_id)
                    continue
                if item["evidence_id"] not in record["evidence_ids"]:
                    issues.error("coverage.evidence_not_bound", "%s/%s does not bind independent evidence %s" % (slide_id, content_id, item["evidence_id"]), slide_id=slide_id, item_id=content_id, coverage_id=coverage_id, evidence_id=item["evidence_id"])
                evidence_result = resolver.results.get(item["evidence_id"], {})
                if not evidence_result.get("valid"):
                    issues.error("coverage.evidence_invalid", "%s is adopted without valid independent source evidence" % coverage_id, slide_id=slide_id, coverage_id=coverage_id, evidence_id=item["evidence_id"])
                for term in required_terms:
                    if not term_visible(term, record["text"]):
                        issues.error("coverage.visible_scope_missing", "%s/%s omits visible scope/qualifier %r required by %s" % (slide_id, content_id, term, coverage_id), slide_id=slide_id, item_id=content_id, coverage_id=coverage_id, scope_term=term)
            if item["kind"] == "ablation" and item["requirement"] == "core" and item.get("evidence_form") == "quantitative":
                comparison = item["direct_comparison"]
                comparison_text = "\n".join(records[ref]["text"] for ref in content_ids if ref in records)
                for term in comparison["condition_terms"]:
                    if not term_visible(term, comparison_text):
                        issues.error("coverage.comparison_condition_missing", "%s adopted quantitative ablation omits visible split/condition %r" % (coverage_id, term), slide_id=slide_id, coverage_id=coverage_id, condition_term=term)
                for field in ("metric", "reference_value", "treatment_value"):
                    value = comparison[field]
                    if not term_visible(value, comparison_text):
                        issues.error("coverage.comparison_value_missing", "%s adopted quantitative ablation omits visible %s %r" % (coverage_id, field, value), slide_id=slide_id, coverage_id=coverage_id, comparison_field=field, expected=value)
    deferrals = sb.get("coverage_deferrals")
    if not isinstance(deferrals, list):
        issues.error("coverage.deferrals_missing", "coverage_deferrals must be an array (empty is allowed)")
        deferrals = []
    for deferral in deferrals:
        if not isinstance(deferral, dict) or not safe_id(deferral.get("coverage_id")):
            issues.error("coverage.deferral_invalid", "malformed coverage deferral")
            continue
        coverage_id = deferral["coverage_id"]
        item = coverage["by_id"].get(coverage_id)
        if item is None:
            issues.error("coverage.unknown_id", "deferral references unknown coverage item %s" % coverage_id, coverage_id=coverage_id)
            continue
        if coverage_id in planned:
            issues.error("coverage.duplicate_decision", "%s has both adoption and deferral decisions" % coverage_id, coverage_id=coverage_id)
            continue
        planned[coverage_id] = ("defer", None)
        if item["requirement"] == "core":
            issues.error("coverage.core_deferred", "core coverage item %s cannot be deferred; reduce scope only through a new independently justified inventory" % coverage_id, coverage_id=coverage_id)
        if deferral.get("reason_code") not in DEFER_REASONS or len(normalize_text(deferral.get("reason"))) < 20 or len(normalize_text(deferral.get("impact"))) < 12:
            issues.error("coverage.deferral_reason", "selective deferral %s needs a valid reason_code, a specific reason (>=20 chars), and impact (>=12 chars)" % coverage_id, coverage_id=coverage_id)
    for coverage_id, item in coverage["by_id"].items():
        if coverage_id not in planned:
            issues.error("coverage.missing_decision", "independent item %s (%s) has no adopt/defer decision" % (coverage_id, item["label"]), coverage_id=coverage_id, kind=item["kind"])
    return planned


def coverage_summary(coverage, planned):
    adopted = sum(1 for decision, _ in planned.values() if decision == "adopt")
    deferred = sum(1 for decision, _ in planned.values() if decision == "defer")
    return {
        "independent_denominator": len(coverage["items"]),
        "adopted": adopted, "deferred": deferred,
        "core": sum(1 for item in coverage["items"] if item["requirement"] == "core"),
        "selective": sum(1 for item in coverage["items"] if item["requirement"] == "selective"),
        "complete_decisions": len(planned) == len(coverage["items"]),
    }
