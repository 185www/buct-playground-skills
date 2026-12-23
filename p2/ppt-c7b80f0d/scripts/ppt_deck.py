#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evidence-bound editing of a real PPTX starting deck, with honest rendering audits.

Python 3 CLI.  Runtime dependencies are python-pptx 1.0.2, lxml, Pillow, pypdf,
and the external programs pdftoppm, pdfinfo, pdffonts and LibreOffice (soffice).
No dependency is installed by this file.  Formal-run defaults are /input,
/app/work and /app/output.  This module is independent of ppt_foundation.py.

Typical sequence (all paths may be overridden)::

  python3 ppt_deck.py inspect-deck --deck /input/starting.pptx
  python3 ppt_deck.py prepare --storyboard /app/work/storyboard.json \
      --case /input/case.json
  python3 ppt_deck.py build --storyboard /app/work/storyboard.json \
      --deck /input/starting.pptx --pptx /app/output/presentation.pptx
  python3 ppt_deck.py export --pptx /app/output/presentation.pptx \
      --engine soffice
  python3 ppt_deck.py audit --storyboard /app/work/storyboard.json \
      --deck /input/starting.pptx --pptx /app/output/presentation.pptx \
      --pdf /app/output/presentation.pdf --png-dir /app/output/png \
      --case /input/case.json --visual-review /app/work/visual-review.json \
      --require-human-review

Storyboard JSON generic structure
---------------------------------
The Agent supplies evidence_inventory before slide ordering.  The script checks
it; it does not invent scientific content.  The structure is::

  {
    "schema_version": "1.0",
    "case_id": "...",
    "frozen": {
      "audience": "...", "total_minutes": 20, "slide_count": 10,
      "timing_basis": "planning_estimate_not_rehearsed",
      "target_software": {"name": "...", "version": "..."},
      "constraint_sources": ["case.json#...", "..."]
    },
    "sources": {
      "source_id": {"path": "paper.pdf or paper.xml", "sha256": "64 hex"}
    },
    "source_coverage": {"path": "independent-coverage.json", "sha256": "64 hex"},
    "coverage_deferrals": [{"coverage_id": "...", "reason_code": "...",
                            "reason": "...", "impact": "..."}],
    "evidence_inventory": [{
      "evidence_id": "...", "source_id": "...",
      "classification": "paper_method|paper_result|other_work|schematic|limitation|metadata|unreported",
      "topic": "problem|method|result|comparison|limitation",
      "pdf_page": 1, "xml_path": "/article/...",
      "figure": "Figure 1", "table": "Table 1", "equation": "(1)",
      "section": "...", "quote": "minimal exact supporting quote",
      "conditions": "...", "scope_terms": ["base or other required visible scope"]
    }],
    "slides": [{
      "slide_id": "...", "layout": "exact layout name or Master::Layout",
      "narrative_role": "problem|method|result|limitation|conclusion|cover",
      "title": "...", "title_evidence_ids": ["..."],
      "claim": "...", "claim_evidence_ids": ["..."],
      "duration_seconds": 120,
      "items": [{"item_id": "...", "role": "...", "text": "...",
                 "evidence_ids": ["..."], "level": 0}],
      "visuals": [{
        "visual_id": "...", "kind": "source_crop|editable_table|editable_text",
        "source_id": "...", "evidence_ids": ["..."], "pdf_page": 1,
        "crop": [0.1, 0.1, 0.9, 0.6], "caption": "Figure 1. ...",
        "columns": ["..."], "rows": [["..."]],
        "row_evidence_ids": [["row-specific evidence ID"]],
        "data_extraction": "text_table|manual_verified",
        "limitation": "...", "box": [0.1, 0.3, 0.8, 0.5],
        "text": "editable text or a linear Unicode formula"
      }],
      "coverage_adoptions": [{"coverage_id": "...", "content_ids": ["..."],
                              "visible_scope_terms": ["..."]}],
      "notes": [{"note_id": "...", "text": "...", "evidence_ids": ["..."]}],
      "audience_fit": "...",
      "slots": {
        "title": {"placeholder_idx": 0},
        "body": {"placeholder_idx": 1, "box": [0.1, 0.35, 0.8, 0.5]},
        "claim": {"shape_id": 7, "box": [0.1, 0.2, 0.8, 0.1]},
        "items": {"item_id": {"placeholder_idx": 2}},
        "visuals": {"visual_id": {"shape_id": 9}}
      }
    }],
    "allow_slide_add_remove": false
  }

A slot integer is shorthand for placeholder_idx.  shape_id addresses an existing
shape; placeholder_idx addresses an existing slide placeholder.  Missing layouts
or required title/body/subtitle placeholders are errors, never invitations to use
a default theme.  Existing slides must already use the requested layout.  New
slides use that named layout; deleting surplus slides requires the explicit root
or frozen allow_slide_add_remove=true.  A source path is resolved relative to the
case file, /input (or --input), then the storyboard directory.  Every declared
source hash is checked by prepare, build and audit.

PDF pages are one-based physical pages, not printed page labels.  Quote matching
uses Unicode NFKC and whitespace normalization.  A quote must occur in that one
PDF page or XML XPath passage.  Empty quotes are accepted only for classification
unreported, where the absence remains a limitation rather than positive evidence.
Figure/table labels must occur at the same locator.  Numbers and complete
number+unit measurements in title, claim, body and notes must be present in the
bound minimal quotes and structural labels (cover/page-number-only exceptions).
Each editable-table row requires row_evidence_ids; source-faithful text cells,
entities, attribution, numbers and measurements are checked against that row.
Optional evidence scope_terms must appear in every bound content item, preventing
base/big or dataset scope from surviving only in metadata.  A separate hash-bound
source_coverage file supplies the independent experiment/ablation/variant/method
denominator; every item receives exactly one visible adoption or scoped deferral.
manual_verified tables are recorded as not independently text-rechecked.

prepare validates everything before atomically writing output/evidence-map.json,
output/speaker-notes.md, output/storyboard.snapshot.json and the independent
source-coverage.snapshot.json.  It never waits for
PPT creation.  build also performs prepare first, loads Presentation(deck), edits
only requested slots plus new claim/visual objects, writes notes through
notes_text_frame, saves beside the destination and uses os.replace.  source_crop
renders one physical page with pdftoppm, crops normalized [left,top,right,bottom]
with Pillow, rejects a whole-page crop, and uses aspect-preserving contain.
Every fresh crop is measured for dark ink inside a 1% edge band; audit raises
geometry.crop_edge_content when ink reaches an edge (>=5% of the band) and
geometry.crop_edge_near from 1%, because a tight crop can cut a figure, axis or
table row.  The measurement is a deterministic heuristic, not completeness proof.
Editable tables require evidence and text_table or manual_verified; bitmap_only
and generated curves/charts are deliberately unsupported.  editable_text is real
text; formulas are linear editable Unicode text, not native OMML equation objects.
Explicit operator-final line breaks fail during prepare; audit also checks actual
PDF layout text from pdftotext for automatic formula wrapping.

export really invokes headless soffice and pdftoppm and records commands, exit
codes, timestamps, versions, stdout/stderr and hashes in work/deck-export.json.
It never synthesizes a PDF or PNG on failure.  audit writes work/deck-audit.json
and work/deck-package.json; any error exits 1, warnings alone may exit 0 but
produce status partial.  Missing
or non-human review is at least a warning, so complete also requires no warnings
and an identified human review declaration (whether or not it was mandatory).
Automated heuristics and a review JSON do not prove scientific truth,
target Office compatibility, or that a particular human actually attended.

Optional visual-review JSON (one entry per current rendered page)::

  {"review_type": "human", "reviewer": "name", "reviewed_at": "ISO time",
   "slides": [{"slide_id": "...", "viewed": true,
     "png_sha256": "current PNG SHA-256",
     "checks": {"overflow": "pass", "overlap": "pass", "crop": "pass",
       "legend": "pass", "fonts": "pass", "master": "pass", "notes": "pass", "formula_wrap": "pass"}}]}

A check may instead be {"checked": true, "status": "pass|not_applicable"}.
Human review is reported as declared evidence, not independently authenticated.
Known limits: XML XPath namespaces must be explicit in xml_path; scanned PDFs
without extractable labels/quotes fail closed; layout/font/overflow checks are
heuristics; LibreOffice export cannot certify PowerPoint compatibility; and
python-pptx preservation is verified again by the package audit rather than assumed.
"""

import argparse
import copy
import datetime as _datetime
import difflib
import hashlib
import importlib
import importlib.metadata
import json
import math
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import zipfile

import ppt_coverage


SCRIPT_VERSION = "3.2.0"
PPTX_VERSION = "1.0.2"
TIMING_BASIS = "planning_estimate_not_rehearsed"
CLASSIFICATIONS = {
    "paper_method", "paper_result", "other_work", "schematic",
    "limitation", "metadata", "unreported",
}
TOPICS = {"problem", "method", "result", "comparison", "limitation"}
ROLES = {"problem", "method", "result", "limitation", "conclusion", "cover"}
VISUAL_KINDS = {"source_crop", "editable_table", "editable_text"}
REQUIRED_NARRATIVE = {"problem", "method", "result", "limitation"}
REQUIRED_TOPICS = {"problem", "method", "result", "limitation"}
GENERATED_PREFIX = "PPT_DECK_"
VISUAL_PREFIX = GENERATED_PREFIX + "VISUAL::"
CAPTION_PREFIX = GENERATED_PREFIX + "CAPTION::"
CLAIM_PREFIX = GENERATED_PREFIX + "CLAIM::"
REVIEW_CHECKS = ("overflow", "overlap", "crop", "legend", "fonts", "master", "notes", "formula_wrap")
CROP_EDGE_BAND_RATIO = 0.01
CROP_EDGE_INK_LEVEL = 200
CROP_EDGE_WARN_FRACTION = 0.01
CROP_EDGE_ERROR_FRACTION = 0.05
NUMBER_RE = re.compile(
    r"(?<![\w.])[-+\u2212]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?"
)
FIGURE_REF_RE = re.compile(
    r"(?i)(?<![A-Za-z])(?:figures?|figs?\.?|图)\s*([S]?\d+(?:\.\d+)*[A-Za-z]?)"
)
TABLE_REF_RE = re.compile(
    r"(?i)(?<![A-Za-z])(?:tables?|表)\s*([S]?\d+(?:\.\d+)*[A-Za-z]?)"
)
UNITS = (
    "°C", "°F", "μmol", "µmol", "nmol", "mmol", "mol", "μM", "µM", "nM", "mM", "M",
    "kHz", "MHz", "GHz", "THz", "Hz", "keV", "MeV", "GeV", "eV", "kJ", "kcal", "J",
    "kPa", "MPa", "GPa", "Pa", "bar", "mbar", "atm", "rpm", "dpi",
    "weeks", "week", "days", "day", "hours", "hour", "hrs", "hr", "min", "ms", "ns", "μs", "µs", "s",
    "kg", "mg", "μg", "µg", "ng", "g", "km", "cm", "mm", "μm", "µm", "nm", "m",
    "mL", "μL", "µL", "nL", "L", "mV", "kV", "V", "mA", "A", "W", "K",
    "%", "‰", "倍", "年", "月", "日", "页", "篇", "例", "组", "次", "个", "种",
)


class DeckError(Exception):
    """A validation, dependency, rendering, or deck-editing failure."""


class Issues:
    """Structured audit findings; warnings are never promoted to complete."""

    def __init__(self):
        self.errors = []
        self.warnings = []

    def error(self, code, message, **context):
        record = {"code": code, "message": str(message)}
        record.update({k: v for k, v in context.items() if v is not None})
        self.errors.append(record)

    def warning(self, code, message, **context):
        record = {"code": code, "message": str(message)}
        record.update({k: v for k, v in context.items() if v is not None})
        self.warnings.append(record)

    def extend(self, other):
        self.errors.extend(copy.deepcopy(other.errors))
        self.warnings.extend(copy.deepcopy(other.warnings))

    def raise_if_errors(self, phase):
        if self.errors:
            detail = "\n".join(
                "[%s] %s" % (e["code"], e["message"]) for e in self.errors[:40]
            )
            if len(self.errors) > 40:
                detail += "\n... %d additional errors" % (len(self.errors) - 40)
            raise DeckError("%s validation failed (%d errors):\n%s" %
                            (phase, len(self.errors), detail))


def utc_now():
    return _datetime.datetime.now(_datetime.timezone.utc).isoformat()


def normalize_text(value):
    value = unicodedata.normalize("NFKC", str(value or ""))
    return " ".join(value.replace("\u00ad", "").split())


def canonical_cell_text(value):
    """Canonicalize source-faithful table cells without ignoring entity words."""
    text = unicodedata.normalize("NFKC", str(value or "")).lower()
    text = text.replace("‑", "-").replace("–", "-").replace("—", "-")
    return re.sub(r"[\s_]+", "", text)


def json_identity(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def read_json(path, label="JSON"):
    path = Path(path)
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle, parse_constant=lambda x: (_ for _ in ()).throw(
                ValueError("non-standard JSON constant %s" % x)))
    except FileNotFoundError:
        raise DeckError("%s not found: %s" % (label, path))
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise DeckError("cannot read %s %s: %s: %s" %
                        (label, path, type(exc).__name__, exc)) from exc


def read_json_object(path, label="JSON"):
    value = read_json(path, label)
    if not isinstance(value, dict):
        raise DeckError("%s must contain a JSON object: %s" % (label, path))
    return value


def atomic_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=str(path.parent), prefix="." + path.name + ".",
                                    suffix=".tmp")
    committed = False
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, str(path))
        committed = True
    finally:
        if not committed:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass


def atomic_json(path, value):
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def atomic_copy(source, destination):
    source, destination = Path(source), Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=str(destination.parent),
                                    prefix="." + destination.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as out, source.open("rb") as inp:
            shutil.copyfileobj(inp, out, 1024 * 1024)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, str(destination))
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass


def sha256_file(path):
    digest = hashlib.sha256()
    try:
        with Path(path).open("rb") as handle:
            while True:
                block = handle.read(1024 * 1024)
                if not block:
                    break
                digest.update(block)
    except OSError as exc:
        raise DeckError("cannot hash %s: %s: %s" % (path, type(exc).__name__, exc)) from exc
    return digest.hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def require_pptx():
    try:
        version = importlib.metadata.version("python-pptx")
    except importlib.metadata.PackageNotFoundError as exc:
        raise DeckError("python-pptx 1.0.2 is required") from exc
    if version != PPTX_VERSION:
        raise DeckError("python-pptx %s found; this CLI requires exactly %s" %
                        (version, PPTX_VERSION))
    try:
        module = importlib.import_module("pptx")
        enums = importlib.import_module("pptx.enum.shapes")
        text_enums = importlib.import_module("pptx.enum.text")
        util = importlib.import_module("pptx.util")
    except ImportError as exc:
        raise DeckError("cannot import python-pptx: %s" % exc) from exc
    return module, enums, text_enums, util


def require_pypdf():
    try:
        return importlib.import_module("pypdf")
    except ImportError as exc:
        raise DeckError("pypdf is required: %s" % exc) from exc


def require_lxml():
    try:
        return importlib.import_module("lxml.etree")
    except ImportError as exc:
        raise DeckError("lxml is required: %s" % exc) from exc


def require_pillow():
    try:
        return importlib.import_module("PIL.Image")
    except ImportError as exc:
        raise DeckError("Pillow is required: %s" % exc) from exc


def require_executable(name):
    path = shutil.which(name)
    if not path:
        raise DeckError("required external executable not found on PATH: %s" % name)
    return path


def run_process(command, timeout=300):
    started = utc_now()
    begin = time.monotonic()
    record = {"command": [str(x) for x in command], "started_at": started}
    try:
        completed = subprocess.run(
            [str(x) for x in command], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, errors="replace", timeout=timeout, check=False,
        )
        record.update({
            "exit_code": completed.returncode,
            "stdout": completed.stdout[-30000:],
            "stderr": completed.stderr[-30000:],
        })
    except subprocess.TimeoutExpired as exc:
        record.update({
            "exit_code": None, "timed_out": True,
            "stdout": (exc.stdout or "")[-30000:] if isinstance(exc.stdout, str) else "",
            "stderr": (exc.stderr or "")[-30000:] if isinstance(exc.stderr, str) else "",
        })
    except OSError as exc:
        record.update({"exit_code": None, "os_error": "%s: %s" %
                       (type(exc).__name__, exc)})
    record["finished_at"] = utc_now()
    record["duration_seconds"] = round(time.monotonic() - begin, 6)
    return record


def require_command_success(record, label):
    if record.get("exit_code") != 0:
        raise DeckError("%s failed: command=%s exit=%r stderr=%s" % (
            label, record.get("command"), record.get("exit_code"),
            (record.get("stderr") or record.get("os_error") or "")[-2000:]))


def is_nonempty(value):
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, set)):
        return any(is_nonempty(v) for v in value)
    if isinstance(value, dict):
        return any(is_nonempty(v) for v in value.values())
    return True


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_.-]+", value))


def number(value, label, positive=False, allow_zero=True):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise DeckError("%s must be a finite number" % label)
    if positive and (value < 0 if allow_zero else value <= 0):
        raise DeckError("%s must be %s" % (label, "nonnegative" if allow_zero else "positive"))
    return float(value)


def normalized_box(box, label, crop=False):
    if not isinstance(box, list) or len(box) != 4:
        raise DeckError("%s must contain four normalized numbers" % label)
    vals = [number(v, label) for v in box]
    if crop:
        left, top, right, bottom = vals
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise DeckError("%s crop must satisfy 0<=left<right<=1 and 0<=top<bottom<=1" % label)
        if left == 0 and top == 0 and right == 1 and bottom == 1:
            raise DeckError("%s is a forbidden whole-page screenshot crop" % label)
    else:
        left, top, width, height = vals
        if not (0 <= left <= 1 and 0 <= top <= 1 and width > 0 and height > 0 and
                left + width <= 1.000001 and top + height <= 1.000001):
            raise DeckError("%s must be normalized [left,top,width,height] inside the slide" % label)
    return vals


def extract_case_constraints(case):
    """Find only explicitly supplied case constraints; absent fields stay unknown."""
    result = {}
    if not isinstance(case, dict):
        return result

    def walk(value, depth=0):
        if not isinstance(value, dict) or depth > 8:
            return
        for key, item in value.items():
            if key in ("audience", "target_audience") and "audience" not in result and is_nonempty(item):
                result["audience"] = copy.deepcopy(item)
            elif key == "total_minutes" and "total_minutes" not in result and isinstance(item, (int, float)) and not isinstance(item, bool):
                result["total_minutes"] = item
            elif key == "slide_count" and "slide_count" not in result and isinstance(item, int) and not isinstance(item, bool):
                result["slide_count"] = item
            elif key == "target_software" and "target_software" not in result and isinstance(item, dict):
                result["target_software"] = copy.deepcopy(item)
            if isinstance(item, dict):
                walk(item, depth + 1)
    walk(case)
    return result


def validate_structure(sb, case, case_path, additional_evidence_ids=()):
    if not isinstance(sb, dict):
        raise DeckError("storyboard must be a JSON object")
    for key in ("schema_version", "case_id", "frozen", "sources", "source_coverage",
                "coverage_deferrals", "evidence_inventory", "slides"):
        if key not in sb:
            raise DeckError("storyboard missing required key: %s" % key)
    if not isinstance(sb["schema_version"], str) or not sb["schema_version"].strip():
        raise DeckError("schema_version must be a non-empty string")
    if not isinstance(sb["case_id"], str) or not sb["case_id"].strip():
        raise DeckError("case_id must be a non-empty string")
    if isinstance(case, dict) and case.get("case_id") is not None and case.get("case_id") != sb["case_id"]:
        raise DeckError("storyboard case_id %r differs from case.json case_id %r" %
                        (sb["case_id"], case.get("case_id")))
    frozen = sb["frozen"]
    if not isinstance(frozen, dict):
        raise DeckError("frozen must be an object")
    for key in ("audience", "total_minutes", "slide_count", "timing_basis",
                "target_software", "constraint_sources"):
        if key not in frozen:
            raise DeckError("frozen missing %s" % key)
    if not is_nonempty(frozen["audience"]):
        raise DeckError("frozen.audience must be explicit and non-empty")
    total_minutes = number(frozen["total_minutes"], "frozen.total_minutes", positive=True, allow_zero=False)
    if isinstance(frozen["slide_count"], bool) or not isinstance(frozen["slide_count"], int) or frozen["slide_count"] < 1:
        raise DeckError("frozen.slide_count must be a positive integer")
    if frozen["timing_basis"] != TIMING_BASIS:
        raise DeckError("frozen.timing_basis must be exactly %s" % TIMING_BASIS)
    target = frozen["target_software"]
    if not isinstance(target, dict) or not is_nonempty(target.get("name")) or not is_nonempty(target.get("version")):
        raise DeckError("frozen.target_software needs non-empty name and version")
    if not isinstance(frozen["constraint_sources"], list) or not frozen["constraint_sources"] or not all(is_nonempty(x) for x in frozen["constraint_sources"]):
        raise DeckError("frozen.constraint_sources must be a non-empty array")

    constraints = extract_case_constraints(case)
    if "audience" in constraints and json_identity(constraints["audience"]) != json_identity(frozen["audience"]):
        raise DeckError("frozen.audience does not match the explicit case constraint")
    if "total_minutes" in constraints and float(constraints["total_minutes"]) != total_minutes:
        raise DeckError("frozen.total_minutes does not match the explicit case constraint")
    if "slide_count" in constraints and constraints["slide_count"] != frozen["slide_count"]:
        raise DeckError("frozen.slide_count does not match the explicit case constraint")
    if "target_software" in constraints:
        requested = constraints["target_software"]
        for key in ("name", "version"):
            if is_nonempty(requested.get(key)) and str(requested[key]) != str(target[key]):
                raise DeckError("frozen.target_software.%s does not match the explicit case constraint" % key)

    sources = sb["sources"]
    if not isinstance(sources, dict) or not sources:
        raise DeckError("sources must be a non-empty object")
    for source_id, source in sources.items():
        if not valid_id(source_id) or not isinstance(source, dict):
            raise DeckError("invalid source_id or source record: %r" % source_id)
        if not is_nonempty(source.get("path")) or not re.fullmatch(r"[0-9a-fA-F]{64}", str(source.get("sha256", ""))):
            raise DeckError("source %s needs path and a 64-hex sha256" % source_id)

    inventory = sb["evidence_inventory"]
    if not isinstance(inventory, list) or not inventory:
        raise DeckError("evidence_inventory must be supplied before slides and be non-empty")
    evidence_ids = set()
    inventory_topics = set()
    for index, evidence in enumerate(inventory):
        label = "evidence_inventory[%d]" % index
        if not isinstance(evidence, dict) or not valid_id(evidence.get("evidence_id")):
            raise DeckError("%s needs a safe unique evidence_id" % label)
        evidence_id = evidence["evidence_id"]
        if evidence_id in evidence_ids:
            raise DeckError("duplicate evidence_id: %s" % evidence_id)
        evidence_ids.add(evidence_id)
        if evidence.get("source_id") not in sources:
            raise DeckError("%s references unknown source_id" % evidence_id)
        if evidence.get("classification") not in CLASSIFICATIONS or evidence.get("topic") not in TOPICS:
            raise DeckError("%s has invalid classification or topic" % evidence_id)
        inventory_topics.add(evidence["topic"])
        if evidence.get("classification") != "unreported" and not is_nonempty(evidence.get("quote")):
            raise DeckError("%s needs a minimal exact quote (only unreported may omit it)" % evidence_id)
        if len(str(evidence.get("quote", ""))) > 1200:
            raise DeckError("%s quote is not minimal (over 1200 characters)" % evidence_id)
        if "scope_terms" in evidence:
            terms = evidence["scope_terms"]
            if (not isinstance(terms, list) or not terms or
                    any(not isinstance(term, str) or not term.strip() for term in terms)):
                raise DeckError("%s scope_terms must be a non-empty array of visible scope labels" % evidence_id)
        if evidence.get("pdf_page") is not None and (isinstance(evidence["pdf_page"], bool) or not isinstance(evidence["pdf_page"], int) or evidence["pdf_page"] < 1):
            raise DeckError("%s pdf_page must be a one-based positive integer" % evidence_id)
    missing_topics = REQUIRED_TOPICS - inventory_topics
    if missing_topics:
        raise DeckError("evidence inventory does not cover topics: %s" % ", ".join(sorted(missing_topics)))
    evidence_ids.update(additional_evidence_ids)

    slides = sb["slides"]
    if not isinstance(slides, list) or len(slides) != frozen["slide_count"]:
        raise DeckError("slides length must exactly equal frozen.slide_count")
    slide_ids, narrative = set(), set()
    for slide_index, slide in enumerate(slides):
        label = "slides[%d]" % slide_index
        if not isinstance(slide, dict) or not valid_id(slide.get("slide_id")):
            raise DeckError("%s needs a safe slide_id" % label)
        slide_id = slide["slide_id"]
        if slide_id in slide_ids:
            raise DeckError("duplicate slide_id: %s" % slide_id)
        slide_ids.add(slide_id)
        if not is_nonempty(slide.get("layout")) or slide.get("narrative_role") not in ROLES:
            raise DeckError("%s needs layout and a valid narrative_role" % slide_id)
        narrative.add(slide["narrative_role"])
        if not is_nonempty(slide.get("title")):
            raise DeckError("%s title must be non-empty" % slide_id)
        if slide["narrative_role"] != "cover" and not is_nonempty(slide.get("claim")):
            raise DeckError("%s non-cover claim must be non-empty" % slide_id)
        number(slide.get("duration_seconds"), slide_id + ".duration_seconds", positive=True, allow_zero=False)
        if not is_nonempty(slide.get("audience_fit")):
            raise DeckError("%s audience_fit must be non-empty" % slide_id)
        for field in ("title_evidence_ids", "claim_evidence_ids"):
            refs = slide.get(field)
            if not isinstance(refs, list) or not refs or any(ref not in evidence_ids for ref in refs):
                raise DeckError("%s %s must reference known evidence and be non-empty" % (slide_id, field))
        if slide["narrative_role"] == "cover" and not is_nonempty(slide.get("claim")) and slide.get("claim_evidence_ids"):
            # The metadata/title evidence still binds the cover; an empty claim is allowed.
            pass
        for field, id_key in (("items", "item_id"), ("notes", "note_id"), ("visuals", "visual_id")):
            entries = slide.get(field)
            if not isinstance(entries, list):
                raise DeckError("%s %s must be an array" % (slide_id, field))
            if field == "notes" and not entries:
                raise DeckError("%s requires non-empty notes" % slide_id)
            seen = set()
            for entry in entries:
                if not isinstance(entry, dict) or not valid_id(entry.get(id_key)) or entry[id_key] in seen:
                    raise DeckError("%s %s has missing/duplicate/unsafe %s" % (slide_id, field, id_key))
                seen.add(entry[id_key])
                refs = entry.get("evidence_ids")
                if not isinstance(refs, list) or not refs or any(ref not in evidence_ids for ref in refs):
                    raise DeckError("%s %s %s has invalid evidence_ids" % (slide_id, field, entry[id_key]))
                if field in ("items", "notes") and not is_nonempty(entry.get("text")):
                    raise DeckError("%s %s %s text must be non-empty" % (slide_id, field, entry[id_key]))
                if field == "items" and not is_nonempty(entry.get("role")):
                    raise DeckError("%s item %s needs role" % (slide_id, entry[id_key]))
                if field == "items" and "level" in entry and (isinstance(entry["level"], bool) or not isinstance(entry["level"], int) or not 0 <= entry["level"] <= 4):
                    raise DeckError("%s item %s level must be 0..4" % (slide_id, entry[id_key]))
                if field == "visuals":
                    validate_visual_structure(entry, slide_id, evidence_ids, sources)
        if slide.get("slots") is not None and not isinstance(slide["slots"], dict):
            raise DeckError("%s slots must be an object" % slide_id)
    missing_roles = REQUIRED_NARRATIVE - narrative
    if missing_roles:
        raise DeckError("slide narrative does not cover: %s" % ", ".join(sorted(missing_roles)))
    allow = sb.get("allow_slide_add_remove", frozen.get("allow_slide_add_remove", False))
    if not isinstance(allow, bool):
        raise DeckError("allow_slide_add_remove must be boolean")
    return {
        "constraints": constraints,
        "total_seconds": total_minutes * 60.0,
        "allow_slide_add_remove": allow,
        "case_path": str(case_path) if case_path else None,
    }


def validate_visual_structure(visual, slide_id, evidence_ids, sources):
    visual_id = visual["visual_id"]
    kind = visual.get("kind")
    if kind not in VISUAL_KINDS:
        raise DeckError("%s visual %s has unsupported kind %r; generated curves/charts are unsupported" %
                        (slide_id, visual_id, kind))
    normalized_box(visual.get("box"), "%s/%s.box" % (slide_id, visual_id))
    if visual.get("source_id") not in sources:
        raise DeckError("%s visual %s needs a known source_id" % (slide_id, visual_id))
    if kind == "source_crop":
        normalized_box(visual.get("crop"), "%s/%s.crop" % (slide_id, visual_id), crop=True)
        if isinstance(visual.get("pdf_page"), bool) or not isinstance(visual.get("pdf_page"), int) or visual["pdf_page"] < 1:
            raise DeckError("%s visual %s needs a one-based physical pdf_page" % (slide_id, visual_id))
        if not is_nonempty(visual.get("caption")):
            raise DeckError("%s source_crop %s needs a figure/table caption" % (slide_id, visual_id))
    elif kind == "editable_table":
        extraction = visual.get("data_extraction")
        if extraction not in ("text_table", "manual_verified"):
            raise DeckError("%s table %s data_extraction must be text_table or manual_verified; bitmap_only cannot be redrawn" %
                            (slide_id, visual_id))
        columns, rows = visual.get("columns"), visual.get("rows")
        if not isinstance(columns, list) or not columns or not all(is_nonempty(c) for c in columns):
            raise DeckError("%s table %s needs non-empty columns" % (slide_id, visual_id))
        if not isinstance(rows, list) or not rows:
            raise DeckError("%s table %s needs at least one data row" % (slide_id, visual_id))
        for row in rows:
            if isinstance(row, list):
                if len(row) != len(columns):
                    raise DeckError("%s table %s row width differs from columns" % (slide_id, visual_id))
            elif isinstance(row, dict):
                if any(column not in row for column in columns):
                    raise DeckError("%s table %s object row lacks a declared column" % (slide_id, visual_id))
            else:
                raise DeckError("%s table %s rows must be arrays or objects" % (slide_id, visual_id))
        row_evidence = visual.get("row_evidence_ids")
        if (not isinstance(row_evidence, list) or len(row_evidence) != len(rows) or
                any(not isinstance(refs, list) or not refs or
                    any(ref not in evidence_ids for ref in refs) for refs in row_evidence)):
            raise DeckError("%s table %s requires one non-empty row_evidence_ids array per data row, with known evidence IDs" %
                            (slide_id, visual_id))
        if not is_nonempty(visual.get("limitation")):
            raise DeckError("%s table %s must record a limitation (use none_known only if justified)" %
                            (slide_id, visual_id))
    elif kind == "editable_text" and not is_nonempty(visual.get("text")):
        raise DeckError("%s editable_text %s needs text" % (slide_id, visual_id))


class EvidenceResolver:
    """Resolve hashes and minimal evidence locators, with deterministic caches."""

    def __init__(self, sb, storyboard_path, input_dir, case_path, case, issues):
        self.sb = sb
        self.storyboard_path = Path(storyboard_path).resolve()
        self.input_dir = Path(input_dir).resolve()
        self.case_path = Path(case_path).resolve() if case_path else None
        self.case = case
        self.issues = issues
        self.source_records = {}
        self.readers = {}
        self.page_text = {}
        self.xml_docs = {}
        self.xml_text = {}
        self.results = {}
        self._resolve_sources()

    def _candidates(self, relative):
        bases = []
        if self.case_path is not None:
            bases.append(self.case_path.parent)
        bases.extend((self.input_dir, self.storyboard_path.parent))
        result = []
        for base in bases:
            candidate = (base / relative).resolve()
            if candidate not in result:
                result.append(candidate)
        return result

    def _resolve_sources(self):
        for source_id, declared in self.sb["sources"].items():
            raw_path = Path(str(declared["path"]))
            candidates = [raw_path.resolve()] if raw_path.is_absolute() else self._candidates(raw_path)
            existing = [p for p in candidates if p.is_file()]
            record = {
                "source_id": source_id, "declared_path": declared["path"],
                "expected_sha256": str(declared["sha256"]).lower(),
                "resolved_path": str(existing[0] if existing else candidates[0]),
                "actual_sha256": None, "valid": False,
            }
            if not existing:
                self.issues.error("source.missing", "source %s not found; tried %s" %
                                  (source_id, ", ".join(str(p) for p in candidates)), source_id=source_id)
            else:
                if len(existing) > 1:
                    hashes = []
                    for path in existing:
                        try:
                            hashes.append(sha256_file(path))
                        except DeckError:
                            hashes.append("unreadable")
                    if len(set(hashes)) > 1:
                        self.issues.error("source.ambiguous", "relative source %s resolves to different files: %s" %
                                          (source_id, ", ".join(str(p) for p in existing)), source_id=source_id)
                actual = sha256_file(existing[0])
                record["actual_sha256"] = actual
                if actual.lower() != record["expected_sha256"]:
                    self.issues.error("source.hash_mismatch", "source %s expected %s but actual %s" %
                                      (source_id, record["expected_sha256"], actual), source_id=source_id)
                else:
                    record["valid"] = True
            self.source_records[source_id] = record

    def source_path(self, source_id):
        record = self.source_records[source_id]
        if not record["valid"]:
            raise DeckError("source %s is missing, ambiguous, or has the wrong hash" % source_id)
        return Path(record["resolved_path"])

    def _pdf_reader(self, source_id):
        if source_id in self.readers:
            return self.readers[source_id]
        pypdf = require_pypdf()
        path = self.source_path(source_id)
        try:
            reader = pypdf.PdfReader(str(path), strict=False)
            if reader.is_encrypted:
                raise DeckError("source %s is encrypted; no password/decryption is attempted" % source_id)
            self.readers[source_id] = reader
            return reader
        except DeckError:
            raise
        except Exception as exc:
            raise DeckError("cannot open source PDF %s: %s: %s" %
                            (source_id, type(exc).__name__, exc)) from exc

    def _pdf_page_text(self, source_id, page):
        key = (source_id, page)
        if key in self.page_text:
            return self.page_text[key]
        reader = self._pdf_reader(source_id)
        if page > len(reader.pages):
            raise DeckError("source %s has %d pages, not physical page %d" %
                            (source_id, len(reader.pages), page))
        try:
            text = reader.pages[page - 1].extract_text() or ""
        except Exception as exc:
            raise DeckError("cannot extract source %s page %d: %s: %s" %
                            (source_id, page, type(exc).__name__, exc)) from exc
        self.page_text[key] = text
        return text

    def _xml_passage(self, source_id, xpath):
        key = (source_id, xpath)
        if key in self.xml_text:
            return self.xml_text[key]
        etree = require_lxml()
        path = self.source_path(source_id)
        try:
            if source_id not in self.xml_docs:
                parser = etree.XMLParser(resolve_entities=False, no_network=True,
                                         recover=False, huge_tree=False)
                self.xml_docs[source_id] = etree.parse(str(path), parser)
            if not isinstance(xpath, str) or not xpath.strip():
                raise DeckError("XML evidence source %s requires xml_path" % source_id)
            namespaces = {k: v for k, v in (self.xml_docs[source_id].getroot().nsmap or {}).items() if k}
            nodes = self.xml_docs[source_id].xpath(xpath, namespaces=namespaces)
            if isinstance(nodes, (str, float, bool)):
                texts = [str(nodes)]
            else:
                texts = []
                for node in nodes:
                    if isinstance(node, str):
                        texts.append(node)
                    elif hasattr(node, "itertext"):
                        texts.append("".join(node.itertext()))
                    else:
                        texts.append(str(node))
            text = "\n".join(texts)
            if not normalize_text(text):
                raise DeckError("XML XPath %s selected no passage text in %s" % (xpath, source_id))
            self.xml_text[key] = text
            return text
        except DeckError:
            raise
        except Exception as exc:
            raise DeckError("cannot resolve XML evidence %s XPath %r: %s: %s" %
                            (source_id, xpath, type(exc).__name__, exc)) from exc

    @staticmethod
    def label_number(value, kind):
        text = normalize_text(value)
        pattern = FIGURE_REF_RE if kind == "figure" else TABLE_REF_RE
        match = pattern.search(text)
        if match:
            return match.group(1).upper()
        match = re.fullmatch(r"(?i)([S]?\d+(?:\.\d+)*[A-Za-z]?)", text)
        return match.group(1).upper() if match else None

    @classmethod
    def label_exists(cls, text, value, kind):
        number_part = cls.label_number(value, kind)
        if not number_part:
            return False
        if kind == "figure":
            # A sentence-final period is valid punctuation, but a decimal suffix
            # such as the .1 in Table 6.1 must not be mistaken for Table 6.
            pattern = (r"(?i)(?<![A-Za-z])(?:figures?|figs?\.?|图)\s*" + re.escape(number_part) +
                       r"(?![A-Za-z0-9]|\.\d)")
        else:
            pattern = (r"(?i)(?<![A-Za-z])(?:tables?|表)\s*" + re.escape(number_part) +
                       r"(?![A-Za-z0-9]|\.\d)")
        return bool(re.search(pattern, normalize_text(text)))

    def resolve_evidence(self, evidence):
        evidence_id = evidence["evidence_id"]
        if evidence_id in self.results:
            return self.results[evidence_id]
        source_id = evidence["source_id"]
        source = self.source_records[source_id]
        locator = {key: copy.deepcopy(evidence.get(key)) for key in
                   ("pdf_page", "xml_path", "figure", "table", "equation", "section", "conditions")
                   if evidence.get(key) not in (None, "")}
        result = {
            "evidence_id": evidence_id, "source_id": source_id,
            "classification": evidence["classification"], "topic": evidence["topic"],
            "source_path": source["resolved_path"],
            "expected_sha256": source["expected_sha256"],
            "actual_sha256": source["actual_sha256"],
            "locator": locator, "minimal_quote": evidence.get("quote") or None,
            "scope_terms": copy.deepcopy(evidence.get("scope_terms", [])),
            "valid": False, "locator_text": "",
        }
        self.results[evidence_id] = result
        try:
            path = self.source_path(source_id)
            suffix = path.suffix.lower()
            if suffix == ".pdf":
                if evidence.get("pdf_page") is None:
                    raise DeckError("PDF evidence %s requires pdf_page" % evidence_id)
                text = self._pdf_page_text(source_id, evidence["pdf_page"])
            elif suffix in (".xml", ".nxml", ".xhtml", ".html", ".htm"):
                text = self._xml_passage(source_id, evidence.get("xml_path"))
            else:
                raise DeckError("evidence %s source must be PDF or XML, not %s" %
                                (evidence_id, suffix or "<no suffix>"))
            result["locator_text"] = text
            quote = evidence.get("quote")
            if quote and normalize_text(quote) not in normalize_text(text):
                raise DeckError("evidence %s normalized quote is absent from its PDF page/XML passage" % evidence_id)
            for kind in ("figure", "table"):
                if evidence.get(kind) not in (None, "") and not self.label_exists(text, evidence[kind], kind):
                    raise DeckError("evidence %s %s label %r is absent at the declared locator" %
                                    (evidence_id, kind, evidence[kind]))
            if evidence["classification"] == "unreported" and not locator:
                raise DeckError("unreported evidence %s needs a searched page/section/XML locator" % evidence_id)
            result["valid"] = source["valid"]
        except Exception as exc:
            result["error"] = str(exc)
            self.issues.error("evidence.invalid", str(exc), evidence_id=evidence_id, source_id=source_id)
        return result

    def validate_all(self, extra_evidence=()):
        for evidence in list(self.sb["evidence_inventory"]) + list(extra_evidence):
            self.resolve_evidence(evidence)
        return self.results

    def context_text(self, evidence_ids):
        chunks = []
        for evidence_id in evidence_ids:
            result = self.results.get(evidence_id)
            if result and result.get("valid"):
                chunks.extend((result.get("minimal_quote") or "", result.get("locator_text") or ""))
        return "\n".join(chunks)


def numeric_and_unit_tokens(text):
    """Return numeric tokens and exact (number, unit) measurements."""
    text = unicodedata.normalize("NFKC", text).replace("\u2212", "-")
    text = re.sub(r"^\s*\d+[.)]\s+", "", text)
    numbers = []
    for match in NUMBER_RE.finditer(text):
        token = match.group(0)
        if token not in numbers:
            numbers.append(token)
    measurements = []
    unit_pattern = "|".join(re.escape(unit) for unit in sorted(UNITS, key=len, reverse=True))
    measurement = re.compile(NUMBER_RE.pattern + r"\s*(" + unit_pattern + r")(?![A-Za-z])")
    for match in measurement.finditer(text):
        number_match = re.match(NUMBER_RE.pattern, match.group(0))
        pair = (number_match.group(0), match.group(1))
        if pair not in measurements:
            measurements.append(pair)
    return numbers, measurements


def token_in_text(token, text):
    text = unicodedata.normalize("NFKC", text).replace("\u2212", "-")
    # Accept sentence punctuation and compact K/M magnitude suffixes (40K, 17M)
    # while rejecting a numeric prefix of a longer decimal or identifier.
    pattern = (r"(?<![\w.])" + re.escape(token) +
               r"(?=$|[^\w.]|[KkMm](?![A-Za-z])|\.(?!\d))")
    return bool(re.search(pattern, text))


def measurement_in_text(number, unit, text):
    """Bind the complete measurement; a unit letter elsewhere is insufficient."""
    text = unicodedata.normalize("NFKC", text).replace("\u2212", "-")
    pattern = (r"(?<![\w.])" + re.escape(number) + r"\s*" + re.escape(unit) +
               r"(?![A-Za-z])")
    return bool(re.search(pattern, text))


def reference_numbers(text, kind):
    pattern = FIGURE_REF_RE if kind == "figure" else TABLE_REF_RE
    return [match.group(1).upper() for match in pattern.finditer(text)]


NEGATED_STRONG_RES = (
    re.compile(
        r"\b(?:not|never|no|without|cannot|can\s+not|could\s+not|does\s+not|do\s+not|"
        r"did\s+not|is\s+not|are\s+not|was\s+not|were\s+not|fails?\s+to)\b"
        r"(?:\s+(?:a|an|the|any|universal|general|strict|strictly|necessarily|fully|directly|"
        r"independently|causally))*\s*"
        r"(?:guarantee(?:s|d)?|ensures?|prove(?:s|d|n)?|proof|demonstrate(?:s|d)?|"
        r"caus(?:e|es|ed|ing|al|ality)|lead(?:s)?\s+to|result(?:s)?\s+in)\b",
        re.IGNORECASE,
    ),
    re.compile(r"(?:不|未|无|并非|不能|无法|并未)(?:是|为|构成|意味着|代表|普遍|一般|充分|直接|严格){0,4}"
               r"(?:证明|证实|确证|保证|确保|担保|导致|因果关系|必然引起)"),
)


def strong_categories(text):
    normalized = unicodedata.normalize("NFKC", text).lower()
    # Explicitly negated limitations ("not a guarantee", "does not prove")
    # must not be reclassified as positive proof/guarantee claims.  Other strong
    # statements in the same text remain visible to the checks below.
    for pattern in NEGATED_STRONG_RES:
        normalized = pattern.sub(" ", normalized)
    categories = set()
    patterns = {
        "causal": (r"\b(?:caus(?:e|es|ed|ing|al|ality)|lead(?:s)? to|result(?:s)? in)\b", "导致", "因果关系", "必然引起"),
        "proof": (r"\b(?:prove|proves|proved|proven|proof|demonstrate|demonstrates|demonstrated)\b", "证明", "证实", "确证"),
        "guarantee": (r"\b(?:guarantee|guarantees|guaranteed|ensures?)\b", "保证", "确保", "担保"),
    }
    for category, patterns_for_category in patterns.items():
        if any(re.search(pattern, normalized) for pattern in patterns_for_category):
            categories.add(category)
    return categories


def check_copying(note_texts, visible_texts, slide_id, issues):
    normalized_visible = [normalize_text(x) for x in visible_texts if normalize_text(x)]
    combined_visible = normalize_text(" ".join(normalized_visible))
    combined_notes = normalize_text(" ".join(note_texts))
    for index, note in enumerate(note_texts):
        current = normalize_text(note)
        if not current:
            issues.error("notes.empty", "normalized note is empty", slide_id=slide_id, note_index=index)
            continue
        for visible in normalized_visible:
            if current == visible:
                issues.error("notes.copy", "note exactly copies visible slide text", slide_id=slide_id, note_index=index)
                break
            if min(len(current), len(visible)) >= 40:
                similarity = difflib.SequenceMatcher(None, current, visible).ratio()
                if similarity >= 0.78:
                    issues.error("notes.high_overlap", "note has %.3f similarity to visible text" % similarity,
                                 slide_id=slide_id, note_index=index)
                    break
    if min(len(combined_notes), len(combined_visible)) >= 80:
        similarity = difflib.SequenceMatcher(None, combined_notes, combined_visible).ratio()
        if similarity >= 0.70:
            issues.error("notes.page_overlap", "combined notes have %.3f similarity to visible page" % similarity,
                         slide_id=slide_id)


FORMULA_TRAILING_RE = re.compile(r"(?:/|=|\+|\u2212|×|·|\^)\s*$")
FORMULA_HINT_RE = re.compile(
    r"(?:[=√∑∏±≤≥≠]|\b(?:softmax|attention|layernorm|ffn)\s*\(|\bO\s*\()",
    re.IGNORECASE,
)


def formula_wrap_error(line):
    """Detect an operator-final visual line in formula-like editable text."""
    stripped = str(line).strip()
    match = FORMULA_TRAILING_RE.search(stripped)
    if not match:
        return False
    prefix = stripped[:match.start()].rstrip()
    if not prefix:
        return False
    if FORMULA_HINT_RE.search(prefix):
        return True
    # Also catch short variable expressions such as "d_model /" without
    # treating an ordinary English line ending in a slash as a formula.
    return bool(re.fullmatch(r"[A-Za-zΑ-Ωα-ω0-9_₀-₉ᵀᵏᵥˢ]+(?:\s*[()\-+]\s*[A-Za-zΑ-Ωα-ω0-9_₀-₉ᵀᵏᵥˢ]+)*", prefix))


def explicit_formula_wrap(text):
    lines = str(text).splitlines()
    return any(formula_wrap_error(line) for line in lines[:-1])


def validate_semantics(sb, resolver, issues, coverage_items=()):
    evidence_by_id = {e["evidence_id"]: e for e in list(sb["evidence_inventory"]) + list(coverage_items)}
    for slide in sb["slides"]:
        slide_id = slide["slide_id"]
        records = [
            ("title", "title", slide["title"], slide["title_evidence_ids"]),
            ("claim", "claim", slide.get("claim", ""), slide["claim_evidence_ids"]),
        ]
        records.extend(("body", item["item_id"], item["text"], item["evidence_ids"])
                       for item in slide["items"])
        note_records = [("note", note["note_id"], note["text"], note["evidence_ids"])
                        for note in slide["notes"]]
        for visual in slide["visuals"]:
            if is_nonempty(visual.get("caption")):
                records.append(("caption", visual["visual_id"] + ":caption",
                                visual["caption"], visual["evidence_ids"]))
            if visual["kind"] == "editable_text":
                records.append(("visual_text", visual["visual_id"],
                                visual["text"], visual["evidence_ids"]))
        visible_texts = [slide["title"], slide.get("claim", "")]
        visible_texts.extend(item["text"] for item in slide["items"])

        for record_type, item_id, text, evidence_ids in records + note_records:
            if not is_nonempty(text):
                continue
            label = "%s/%s" % (slide_id, item_id)
            quote_context = "\n".join(
                resolver.results[eid].get("minimal_quote") or ""
                for eid in evidence_ids if eid in resolver.results
            )
            if explicit_formula_wrap(text):
                issues.error("formula.explicit_wrap",
                             "%s contains an explicit line break immediately after a formula operator" % label,
                             slide_id=slide_id, item_id=item_id)
            for eid in evidence_ids:
                for term in evidence_by_id[eid].get("scope_terms", []):
                    if not ppt_coverage.term_visible(term, text):
                        issues.error("evidence.scope_mismatch",
                                     "%s omits required visible scope label %r from bound evidence %s" %
                                     (label, term, eid), slide_id=slide_id, item_id=item_id,
                                     evidence_id=eid, scope_term=term)
            # A number elsewhere on the same PDF page is not sufficient: bind
            # values to the item's minimal evidence, not to unrelated rows.
            # Structural labels (section/figure/table/equation) are allowed for
            # references such as §6.1 and Table 2 without reopening full-page text.
            numeric_context = quote_context + "\n" + "\n".join(
                str(evidence_by_id[eid].get(key))
                for eid in evidence_ids
                for key in ("section", "figure", "table", "equation")
                if evidence_by_id[eid].get(key) not in (None, "")
            )
            if slide["narrative_role"] != "cover" and normalize_text(text) != str(slide.get("slide_number", "")):
                numbers_found, measurements_found = numeric_and_unit_tokens(text)
                for token in numbers_found:
                    if not token_in_text(token, numeric_context):
                        issues.error("evidence.number_mismatch", "%s numeric token %r is absent from bound minimal quote(s)/locator labels" %
                                     (label, token), slide_id=slide_id, item_id=item_id, token=token)
                for number, unit in measurements_found:
                    if not measurement_in_text(number, unit, numeric_context):
                        issues.error("evidence.unit_mismatch", "%s measurement %r is absent from bound minimal quote(s)" %
                                     (label, number + " " + unit), slide_id=slide_id, item_id=item_id,
                                     number=number, unit=unit)
            for category in strong_categories(text):
                if category not in strong_categories(quote_context):
                    issues.error("evidence.overclaim", "%s uses %s-strength wording without equally strong bound minimal quote" %
                                 (label, category), slide_id=slide_id, item_id=item_id)
            for kind, pattern in (("figure", FIGURE_REF_RE), ("table", TABLE_REF_RE)):
                referenced = reference_numbers(text, kind)
                if not referenced:
                    continue
                located = {resolver.label_number(evidence_by_id[eid].get(kind), kind)
                           for eid in evidence_ids if evidence_by_id[eid].get(kind) not in (None, "")}
                located.discard(None)
                for ref in referenced:
                    if ref not in located:
                        issues.error("evidence.reference_locator_mismatch",
                                     "%s cites %s %s but bound evidence locators are %s" %
                                     (label, kind, ref, sorted(located) or "none"),
                                     slide_id=slide_id, item_id=item_id)
            normalized = normalize_text(text)
            if len(normalized) >= 180:
                for evidence_id in evidence_ids:
                    quote = normalize_text(evidence_by_id[evidence_id].get("quote", ""))
                    if len(quote) >= 120:
                        similarity = difflib.SequenceMatcher(None, normalized, quote).ratio()
                        if normalized in quote or quote in normalized or similarity >= 0.80:
                            issues.error("content.long_verbatim_copy",
                                         "%s copies or closely paraphrases a long source passage; use bullet phrases" % label,
                                         slide_id=slide_id, item_id=item_id)
                            break

        claim_evidence = [evidence_by_id[eid] for eid in slide["claim_evidence_ids"]]
        role = slide["narrative_role"]
        if role == "method" and not any(e["classification"] == "paper_method" for e in claim_evidence):
            issues.error("evidence.method_provenance", "method slide claim lacks paper_method evidence", slide_id=slide_id)
        if role == "result" and not any(e["classification"] == "paper_result" for e in claim_evidence):
            issues.error("evidence.result_provenance", "result slide claim lacks paper_result evidence", slide_id=slide_id)
        if role == "limitation" and not any(e["classification"] in ("limitation", "unreported") or e["topic"] == "limitation"
                                             for e in claim_evidence):
            issues.error("evidence.limitation_provenance", "limitation slide claim lacks limitation/unreported evidence", slide_id=slide_id)

        for visual in slide["visuals"]:
            visible_texts.extend((visual.get("caption", ""), visual.get("text", "")))
            bound = [evidence_by_id[eid] for eid in visual["evidence_ids"]]
            if visual["kind"] == "source_crop":
                for evidence in bound:
                    for kind in ("figure", "table"):
                        if evidence.get(kind) not in (None, ""):
                            expected = resolver.label_number(evidence[kind], kind)
                            if expected not in reference_numbers(visual["caption"], kind):
                                issues.error("visual.caption_number", "%s/%s caption does not preserve %s %s" %
                                             (slide_id, visual["visual_id"], kind, expected), slide_id=slide_id)
                            if visual["source_id"] != evidence["source_id"] or visual["pdf_page"] != evidence.get("pdf_page"):
                                issues.error("visual.crop_locator", "%s/%s crop source/page differs from bound evidence" %
                                             (slide_id, visual["visual_id"]), slide_id=slide_id)
            elif visual["kind"] == "editable_table":
                if not any(e.get("table") not in (None, "") for e in bound):
                    issues.error("visual.table_locator", "%s/%s editable table has no bound table locator" %
                                 (slide_id, visual["visual_id"]), slide_id=slide_id)
                if visual["data_extraction"] == "text_table":
                    table_text = " ".join(str(c) for c in visual["columns"])
                    for row in visual["rows"]:
                        values = row if isinstance(row, list) else [row[c] for c in visual["columns"]]
                        table_text += " " + " ".join(str(c) for c in values)
                    quote_context = "\n".join(
                        resolver.results[eid].get("minimal_quote") or ""
                        for eid in visual["evidence_ids"] if eid in resolver.results
                    )
                    numbers_found, measurements_found = numeric_and_unit_tokens(table_text)
                    for token in numbers_found:
                        if not token_in_text(token, quote_context):
                            issues.error("visual.table_number", "%s/%s table numeric token %r is absent from bound minimal quote(s)" %
                                         (slide_id, visual["visual_id"], token), slide_id=slide_id)
                    for number, unit in measurements_found:
                        if not measurement_in_text(number, unit, quote_context):
                            issues.error("visual.table_unit", "%s/%s table measurement %r is absent from bound minimal quote(s)" %
                                         (slide_id, visual["visual_id"], number + " " + unit), slide_id=slide_id)
                    visual_tables = {resolver.label_number(e.get("table"), "table")
                                     for e in bound if e.get("table") not in (None, "")}
                    for row_index, row in enumerate(visual["rows"]):
                        refs = visual["row_evidence_ids"][row_index]
                        for eid in refs:
                            evidence = evidence_by_id[eid]
                            row_table = resolver.label_number(evidence.get("table"), "table")
                            if (evidence["source_id"] != visual["source_id"] or
                                    not row_table or row_table not in visual_tables):
                                issues.error("visual.table_row_locator",
                                             "%s/%s row %d evidence does not match the visual source/table" %
                                             (slide_id, visual["visual_id"], row_index + 1),
                                             slide_id=slide_id, row_index=row_index + 1, evidence_id=eid)
                        row_context = "\n".join(
                            [resolver.results[eid].get("minimal_quote") or "" for eid in refs] +
                            [str(evidence_by_id[eid].get(key)) for eid in refs
                             for key in ("section", "table", "equation")
                             if evidence_by_id[eid].get(key) not in (None, "")]
                        )
                        values = row if isinstance(row, list) else [row[c] for c in visual["columns"]]
                        canonical_quote = canonical_cell_text(row_context)
                        classifications = {evidence_by_id[eid]["classification"] for eid in refs}
                        for column, cell in zip(visual["columns"], values):
                            cell_text = str(cell).strip()
                            if not cell_text:
                                continue
                            if canonical_cell_text(cell_text) in canonical_quote:
                                continue
                            attribution_ok = (
                                cell_text.lower() == "prior work" and "other_work" in classifications
                            ) or (
                                cell_text.lower() == "this paper" and
                                bool(classifications & {"paper_result", "paper_method"}) and
                                "other_work" not in classifications
                            )
                            if not attribution_ok:
                                issues.error("visual.table_row_text",
                                             "%s/%s row %d column %r cell %r is not supported by row-specific evidence/attribution" %
                                             (slide_id, visual["visual_id"], row_index + 1, column, cell_text),
                                             slide_id=slide_id, row_index=row_index + 1, column=column)
                        row_text = " ".join(str(c) for c in values)
                        numbers_found, measurements_found = numeric_and_unit_tokens(row_text)
                        for token in numbers_found:
                            if not token_in_text(token, row_context):
                                issues.error("visual.table_row_number",
                                             "%s/%s row %d numeric token %r is absent from row-specific minimal evidence" %
                                             (slide_id, visual["visual_id"], row_index + 1, token),
                                             slide_id=slide_id, row_index=row_index + 1, token=token)
                        for number, unit in measurements_found:
                            if not measurement_in_text(number, unit, row_context):
                                issues.error("visual.table_row_unit",
                                             "%s/%s row %d measurement %r is absent from row-specific minimal evidence" %
                                             (slide_id, visual["visual_id"], row_index + 1, number + " " + unit),
                                             slide_id=slide_id, row_index=row_index + 1, token=unit)
                else:
                    issues.warning("visual.manual_verified_unrechecked",
                                   "%s/%s declares manual_verified; numeric cells were not independently text-rechecked" %
                                   (slide_id, visual["visual_id"]), slide_id=slide_id)
        check_copying([note["text"] for note in slide["notes"]], visible_texts, slide_id, issues)


def validate_storyboard(storyboard_path, input_dir, case_path):
    storyboard_path = Path(storyboard_path)
    sb = read_json_object(storyboard_path, "storyboard")
    case = None
    if case_path:
        candidate = Path(case_path)
        if candidate.is_file():
            case = read_json_object(candidate, "case")
        elif str(case_path) != "/input/case.json":
            raise DeckError("explicit case file not found: %s" % candidate)
    try:
        coverage = ppt_coverage.load_source_coverage(sb, storyboard_path, case)
    except ppt_coverage.CoverageError as exc:
        raise DeckError(str(exc)) from exc
    settings = validate_structure(
        sb, case, case_path,
        additional_evidence_ids={item["evidence_id"] for item in coverage["items"]},
    )
    issues = Issues()
    durations = sum(float(slide["duration_seconds"]) for slide in sb["slides"])
    if durations > settings["total_seconds"] + 1e-6:
        issues.error("timing.overrun", "planned durations %.3fs exceed frozen total %.3fs" %
                     (durations, settings["total_seconds"]))
    elif durations < settings["total_seconds"] * 0.75 - 1e-6:
        issues.warning("timing.underuse", "planned durations %.3fs are below 75%% of frozen total %.3fs" %
                       (durations, settings["total_seconds"]))
    resolver = EvidenceResolver(sb, storyboard_path, input_dir, case_path, case, issues)
    resolver.validate_all(coverage["items"])
    coverage_decisions = ppt_coverage.validate_coverage_plan(sb, coverage, resolver, issues)
    validate_semantics(sb, resolver, issues, coverage["items"])
    return {
        "storyboard": sb, "storyboard_path": storyboard_path.resolve(),
        "coverage": coverage, "coverage_decisions": coverage_decisions,
        "storyboard_sha256": sha256_file(storyboard_path),
        "case": case, "case_path": case_path,
        "case_sha256": sha256_file(case_path) if case_path and Path(case_path).is_file() else None,
        "settings": settings,
        "resolver": resolver, "issues": issues, "planned_seconds": durations,
    }


def public_evidence(result):
    return {key: copy.deepcopy(value) for key, value in result.items() if key != "locator_text"}


def public_coverage_item(item, resolver):
    return {
        "coverage_id": item["coverage_id"], "kind": item["kind"],
        "requirement": item["requirement"], "label": item["label"],
        "source_asset": copy.deepcopy(item["source_asset"]),
        "evidence": public_evidence(resolver.results[item["evidence_id"]]),
    }


def build_prepare_documents(context, output_dir):
    sb = context["storyboard"]
    resolver = context["resolver"]
    slides_map = []
    notes_lines = ["# Speaker notes", "", "case_id: %s" % sb["case_id"],
                   "Timing basis: %s" % TIMING_BASIS, ""]
    for slide in sb["slides"]:
        entries = []

        def add_entry(item_type, item_id, text, evidence_ids, extra=None):
            entry = {
                "item_type": item_type, "item_id": item_id, "text": text,
                "evidence_ids": copy.deepcopy(evidence_ids),
                "evidence": [public_evidence(resolver.results[eid]) for eid in evidence_ids],
            }
            if extra:
                entry.update(copy.deepcopy(extra))
            entries.append(entry)

        add_entry("title", "title", slide["title"], slide["title_evidence_ids"])
        if is_nonempty(slide.get("claim")):
            add_entry("claim", "claim", slide["claim"], slide["claim_evidence_ids"])
        for item in slide["items"]:
            add_entry("body", item["item_id"], item["text"], item["evidence_ids"],
                      {"role": item["role"]})
        for visual in slide["visuals"]:
            text = visual.get("caption") or visual.get("text") or json_identity(visual.get("rows", []))
            add_entry("visual", visual["visual_id"], text, visual["evidence_ids"], {
                "kind": visual["kind"], "source_id": visual["source_id"],
                "source_sha256": resolver.source_records[visual["source_id"]]["actual_sha256"],
                "pdf_page": visual.get("pdf_page"), "crop": visual.get("crop"),
                "box": visual["box"], "caption": visual.get("caption"),
                "data_extraction": visual.get("data_extraction"),
                "limitation": visual.get("limitation"),
                "row_evidence": [[public_evidence(resolver.results[eid]) for eid in refs]
                                 for refs in visual.get("row_evidence_ids", [])],
            })
        for note in slide["notes"]:
            add_entry("note", note["note_id"], note["text"], note["evidence_ids"])
        coverage_adoptions = []
        for adoption in slide.get("coverage_adoptions", []):
            item = context["coverage"]["by_id"].get(adoption.get("coverage_id"))
            if item is None:
                continue
            coverage_adoptions.append({
                "coverage_id": item["coverage_id"], "kind": item["kind"],
                "requirement": item["requirement"], "label": item["label"],
                "content_ids": copy.deepcopy(adoption.get("content_ids", [])),
                "visible_scope_terms": copy.deepcopy(adoption.get("visible_scope_terms", [])),
                "source_asset": copy.deepcopy(item["source_asset"]),
                "evidence": public_evidence(resolver.results[item["evidence_id"]]),
            })
        slides_map.append({
            "slide_id": slide["slide_id"], "narrative_role": slide["narrative_role"],
            "layout": slide["layout"], "duration_seconds": slide["duration_seconds"],
            "audience_fit": copy.deepcopy(slide["audience_fit"]),
            "coverage_adoptions": coverage_adoptions, "items": entries,
        })
        notes_lines.extend(("## %s — %s" % (slide["slide_id"], slide["title"]), ""))
        for note in slide["notes"]:
            notes_lines.extend((note["text"], "", "Evidence: %s" % ", ".join(note["evidence_ids"]), ""))
    evidence_map = {
        "schema_version": "1.0", "case_id": sb["case_id"],
        "case_source": {"path": context.get("case_path"),
                        "sha256": context.get("case_sha256")},
        "frozen": copy.deepcopy(sb["frozen"]),
        "storyboard_sha256": context["storyboard_sha256"],
        "timing_basis": TIMING_BASIS, "planned_seconds": context["planned_seconds"],
        "validation_status": "partial" if context["issues"].warnings else "validated",
        "warnings": copy.deepcopy(context["issues"].warnings),
        "sources": copy.deepcopy(resolver.source_records), "slides": slides_map,
        "source_coverage": {
            "path": str(context["coverage"]["path"]),
            "sha256": context["coverage"]["sha256"],
            "search_scope": copy.deepcopy(context["coverage"]["document"]["search_scope"]),
            "absent_category_rationale": copy.deepcopy(context["coverage"]["document"].get("absent_category_rationale", {})),
            "summary": ppt_coverage.coverage_summary(context["coverage"], context["coverage_decisions"]),
            "items": [public_coverage_item(item, resolver) for item in context["coverage"]["items"]],
            "deferrals": copy.deepcopy(context["storyboard"].get("coverage_deferrals", [])),
        },
    }
    return evidence_map, "\n".join(notes_lines).rstrip() + "\n"


def prepare_outputs(context, output_dir):
    context["issues"].raise_if_errors("prepare")
    output_dir = Path(output_dir)
    evidence_map, notes = build_prepare_documents(context, output_dir)
    # Validation is complete before any of the three early artifacts is committed.
    atomic_json(output_dir / "evidence-map.json", evidence_map)
    atomic_text(output_dir / "speaker-notes.md", notes)
    atomic_json(output_dir / "storyboard.snapshot.json", context["storyboard"])
    atomic_json(output_dir / "source-coverage.snapshot.json", context["coverage"]["document"])
    return evidence_map


def command_prepare(args):
    context = validate_storyboard(args.storyboard, args.input, args.case)
    evidence_map = prepare_outputs(context, args.output)
    print("prepare complete: slides=%d evidence=%d coverage=%d warnings=%d output=%s" % (
        len(context["storyboard"]["slides"]), len(context["storyboard"]["evidence_inventory"]),
        len(context["coverage"]["items"]), len(context["issues"].warnings),
        Path(args.output) / "evidence-map.json"))
    if evidence_map["validation_status"] == "partial":
        print("prepare status is partial because warnings were recorded")
    return 0


def validate_evidence_prefix(sb, case):
    """Validate only source declarations and the general evidence inventory."""
    if not isinstance(sb, dict):
        raise DeckError("evidence preflight input must be a JSON object")
    for key in ("case_id", "sources", "evidence_inventory", "source_coverage"):
        if key not in sb:
            raise DeckError("evidence preflight missing required key: %s" % key)
    if not is_nonempty(sb["case_id"]):
        raise DeckError("evidence preflight case_id must be non-empty")
    if isinstance(case, dict) and case.get("case_id") not in (None, sb["case_id"]):
        raise DeckError("evidence preflight case_id differs from case.json")
    sources = sb["sources"]
    if not isinstance(sources, dict) or not sources:
        raise DeckError("evidence preflight sources must be a non-empty object")
    for source_id, source in sources.items():
        if not valid_id(source_id) or not isinstance(source, dict):
            raise DeckError("invalid preflight source_id or source record: %r" % source_id)
        if not is_nonempty(source.get("path")) or not re.fullmatch(r"[0-9a-fA-F]{64}", str(source.get("sha256", ""))):
            raise DeckError("preflight source %s needs path and a 64-hex sha256" % source_id)
    inventory = sb["evidence_inventory"]
    if not isinstance(inventory, list) or not inventory:
        raise DeckError("evidence preflight evidence_inventory must be non-empty")
    evidence_ids, topics = set(), set()
    for index, evidence in enumerate(inventory):
        label = "evidence_inventory[%d]" % index
        if not isinstance(evidence, dict) or not valid_id(evidence.get("evidence_id")):
            raise DeckError("%s needs a safe evidence_id" % label)
        evidence_id = evidence["evidence_id"]
        if evidence_id in evidence_ids:
            raise DeckError("duplicate preflight evidence_id: %s" % evidence_id)
        evidence_ids.add(evidence_id)
        if evidence.get("source_id") not in sources:
            raise DeckError("preflight %s references unknown source_id" % evidence_id)
        if evidence.get("classification") not in CLASSIFICATIONS or evidence.get("topic") not in TOPICS:
            raise DeckError("preflight %s has invalid classification or topic" % evidence_id)
        topics.add(evidence["topic"])
        if evidence["classification"] != "unreported" and not is_nonempty(evidence.get("quote")):
            raise DeckError("preflight %s needs a minimal exact quote" % evidence_id)
        if len(str(evidence.get("quote", ""))) > 1200:
            raise DeckError("preflight %s quote exceeds 1200 characters" % evidence_id)
        if evidence.get("pdf_page") is not None and (isinstance(evidence["pdf_page"], bool) or not isinstance(evidence["pdf_page"], int) or evidence["pdf_page"] < 1):
            raise DeckError("preflight %s pdf_page must be one-based and positive" % evidence_id)
        if "scope_terms" in evidence:
            terms = evidence["scope_terms"]
            if not isinstance(terms, list) or not terms or any(not is_nonempty(term) for term in terms):
                raise DeckError("preflight %s scope_terms must be a non-empty array of visible labels" % evidence_id)
    missing = REQUIRED_TOPICS - topics
    if missing:
        raise DeckError("preflight evidence inventory does not cover topics: %s" % ", ".join(sorted(missing)))


def command_check_evidence(args):
    """Validate evidence and independent coverage before any slide plan exists."""
    report_path = Path(args.work) / "evidence-preflight.json"
    sb = read_json_object(args.storyboard, "evidence preflight")
    case = read_json_object(args.case, "case") if args.case and Path(args.case).is_file() else None
    if args.case and case is None and str(args.case) != "/input/case.json":
        raise DeckError("explicit case file not found: %s" % args.case)
    issues = Issues()
    coverage = None
    try:
        validate_evidence_prefix(sb, case)
        coverage = ppt_coverage.load_source_coverage(sb, args.storyboard, case)
    except (DeckError, ppt_coverage.CoverageError) as exc:
        issues.error("evidence.preflight_structure", str(exc))
    if coverage is not None:
        resolver = EvidenceResolver(sb, args.storyboard, args.input, args.case, case, issues)
        resolver.validate_all(coverage["items"])
    else:
        resolver = None
    report = {
        "schema_version": "1.0", "created_at": utc_now(),
        "status": "failed" if issues.errors else "validated",
        "case_id": sb.get("case_id"), "slides_validated": False,
        "evidence_count": len(sb.get("evidence_inventory", [])) if isinstance(sb.get("evidence_inventory"), list) else 0,
        "coverage_count": len(coverage["items"]) if coverage else 0,
        "errors": issues.errors, "warnings": issues.warnings,
        "evidence": [public_evidence(value) for value in resolver.results.values()] if resolver else [],
        "scope": "source hashes, evidence syntax, exact locators and independent inventory only; slide semantics still require prepare",
    }
    atomic_json(report_path, report)
    issues.raise_if_errors("evidence preflight")
    print("evidence preflight complete: evidence=%d coverage=%d report=%s" % (
        report["evidence_count"], report["coverage_count"], report_path))
    return 0


def command_scaffold(args):
    """Write non-answer-bearing JSON scaffolds from actual case/input/deck records."""
    work = Path(args.work)
    case = read_json_object(args.case, "case")
    index = read_json_object(work / "source-index.json", "source index")
    inspection = read_json_object(work / "deck-inspection.json", "deck inspection")
    constraints = extract_case_constraints(case)
    for key in ("audience", "total_minutes", "slide_count", "target_software"):
        if key not in constraints:
            raise DeckError("scaffold requires explicit case constraint %s; resolve it in case.json first" % key)
    slide_count = constraints["slide_count"]
    inspected_slides = inspection.get("slides", [])
    if len(inspected_slides) < slide_count:
        raise DeckError("deck inspection has %d slides, fewer than required %d" % (len(inspected_slides), slide_count))
    sources = {}
    pdf_number = xml_number = 0
    for record in index.get("files", []):
        kind = record.get("type")
        if kind not in ("pdf", "xml") or record.get("status") != "extracted" or record.get("encrypted"):
            continue
        if kind == "pdf":
            pdf_number += 1
            alias = "paper" if pdf_number == 1 else "paper_%d" % pdf_number
        else:
            xml_number += 1
            alias = "xml" if xml_number == 1 else "xml_%d" % xml_number
        sources[alias] = {"path": record["path"], "sha256": record["sha256"]}
    if not sources:
        raise DeckError("scaffold found no extracted, unencrypted PDF/XML evidence source")
    total_seconds = int(round(float(constraints["total_minutes"]) * 60))
    base_duration, extra = divmod(total_seconds, slide_count)
    if base_duration < 1:
        raise DeckError("scaffold duration per slide would be below one second")
    slides = []
    for index_in_deck in range(slide_count):
        inspected = inspected_slides[index_in_deck]
        slide_id = "S%02d" % (index_in_deck + 1)
        if index_in_deck == 0:
            role = "cover"
        elif index_in_deck == slide_count - 1:
            role = "limitation"
        elif index_in_deck == 1:
            role = "problem"
        elif index_in_deck == 2:
            role = "method"
        else:
            role = "result"
        shapes = inspected.get("shapes", [])
        title_shape = next((shape for shape in shapes
                            if "TITLE" in str(shape.get("placeholder_type", "")).upper()), None)
        body_words = ("BODY", "OBJECT", "SUBTITLE") if role == "cover" else ("BODY", "OBJECT")
        body_shape = next((shape for shape in shapes
                           if title_shape is not None and shape.get("placeholder_idx") != title_shape.get("placeholder_idx") and
                           any(word in str(shape.get("placeholder_type", "")).upper() for word in body_words)), None)
        slots = {}
        if title_shape is not None:
            slots["title"] = {"placeholder_idx": title_shape["placeholder_idx"], "box": title_shape["box"]}
        if body_shape is not None:
            slots["body"] = {"placeholder_idx": body_shape["placeholder_idx"]}
        if role != "cover" and title_shape is not None and body_shape is not None:
            title_box, body_box = title_shape["box"], body_shape["box"]
            claim_top = round(title_box[1] + title_box[3] + 0.01, 6)
            body_bottom = body_box[1] + body_box[3]
            # Preserve at least 25% slide height for body and 2% gaps around claim.
            available_claim = body_bottom - claim_top - 0.02 - 0.25
            claim_height = round(min(0.09, available_claim), 6)
            if claim_height >= 0.055:
                new_body_top = round(claim_top + claim_height + 0.02, 6)
                slots["claim"] = {"box": [body_box[0], claim_top, body_box[2], claim_height]}
                slots["body"]["box"] = [body_box[0], new_body_top, body_box[2],
                                        round(body_bottom - new_body_top, 6)]
        slides.append({
            "slide_id": slide_id, "layout": inspected["layout"], "narrative_role": role,
            "title": "REPLACE_WITH_SOURCE_BOUND_TITLE",
            "title_evidence_ids": ["REPLACE_EVIDENCE_ID"],
            "claim": "" if role == "cover" else "REPLACE_WITH_ONE_SCOPED_CLAIM",
            "claim_evidence_ids": ["REPLACE_EVIDENCE_ID"],
            "duration_seconds": base_duration + (1 if index_in_deck < extra else 0),
            "items": [] if role == "cover" else [{
                "item_id": slide_id + "-I01", "role": role,
                "text": "REPLACE_WITH_SOURCE_BOUND_VISIBLE_CONTENT",
                "evidence_ids": ["REPLACE_EVIDENCE_ID"], "level": 0,
            }],
            "visuals": [], "coverage_adoptions": [],
            "notes": [{"note_id": slide_id + "-N01",
                       "text": "REPLACE_WITH_NON_DUPLICATIVE_SOURCE_BOUND_SPEAKER_NOTE",
                       "evidence_ids": ["REPLACE_EVIDENCE_ID"]}],
            "audience_fit": "REPLACE_WITH_REASON_FOR_THE_ACTUAL_FROZEN_AUDIENCE",
            "slots": slots,
        })
    storyboard = {
        "schema_version": "1.0", "case_id": case["case_id"],
        "frozen": {
            "audience": constraints["audience"], "total_minutes": constraints["total_minutes"],
            "slide_count": slide_count, "timing_basis": TIMING_BASIS,
            "target_software": constraints["target_software"],
            "constraint_sources": ["case.json#/audience", "case.json#/total_minutes",
                                   "case.json#/slide_count", "case.json#/target_software"],
        },
        "sources": sources,
        "source_coverage": {"path": "source-coverage.json", "sha256": "0" * 64},
        "coverage_deferrals": [], "evidence_inventory": [], "slides": slides,
        "allow_slide_add_remove": False,
    }
    coverage = {
        "schema_version": "1.0", "case_id": case["case_id"],
        "search_scope": {
            "method": "REPLACE_WITH_ACTUAL_BOUNDED_FULL_SOURCE_READING_METHOD",
            "sources_reviewed": "REPLACE_WITH_ACTUAL_SOURCE_AND_REVIEWED_PAGE_FIGURE_TABLE_SCOPE",
        },
        "items": [],
        "absent_category_rationale": {},
    }
    storyboard_path = work / "storyboard.scaffold.json"
    coverage_path = work / "source-coverage.scaffold.json"
    atomic_json(storyboard_path, storyboard)
    atomic_json(coverage_path, coverage)
    report = {
        "schema_version": "1.0", "created_at": utc_now(), "status": "requires_source_derived_content",
        "case_id": case["case_id"], "storyboard_scaffold": str(storyboard_path),
        "source_coverage_scaffold": str(coverage_path), "slide_count": slide_count,
        "sources": sources, "starting_deck_sha256": inspection.get("sha256"),
        "warning": "Not valid input to prepare: replace every placeholder, populate independent evidence/coverage, and update the actual coverage SHA-256.",
    }
    atomic_json(work / "scaffold-report.json", report)
    print("scaffolds written: slides=%d sources=%d; content is intentionally unvalidated" % (slide_count, len(sources)))
    print("storyboard=%s" % storyboard_path)
    print("coverage=%s" % coverage_path)
    return 0


def command_review_template(args):
    """Create or hash-refresh the canonical per-page visual-review structure."""
    work = Path(args.work)
    storyboard = read_json_object(args.storyboard, "storyboard")
    export = read_json_object(work / "deck-export.json", "deck export")
    pngs = export.get("pngs", [])
    slides = storyboard.get("slides", [])
    if len(pngs) != len(slides) or not slides:
        raise DeckError("review template needs one exported PNG per storyboard slide")
    path = work / "visual-review.json"
    previous = {}
    review = {"review_type": "agent_visual", "reviewer": None, "reviewed_at": None,
              "method": "PENDING: open every current PNG, then record actual viewed/checks and completion time."}
    if path.is_file():
        old = read_json_object(path, "existing visual review")
        previous = {entry.get("slide_id"): entry for entry in old.get("slides", []) if isinstance(entry, dict)}
        for key in ("review_type", "reviewer", "reviewed_at", "method"):
            if key in old:
                review[key] = old[key]
    entries = []
    reset = 0
    for slide, png in zip(slides, pngs):
        slide_id = slide["slide_id"]
        old = previous.get(slide_id, {})
        unchanged = old.get("png_sha256") == png["sha256"]
        checks = copy.deepcopy(old.get("checks", {})) if unchanged else {key: "pending" for key in REVIEW_CHECKS}
        viewed = old.get("viewed") is True if unchanged else False
        if not unchanged:
            reset += 1
        entries.append({"slide_id": slide_id, "viewed": viewed, "png": png["file"],
                        "png_sha256": png["sha256"], "checks": checks})
    review["slides"] = entries
    atomic_json(path, review)
    print("visual review template=%s pages=%d reset_or_new=%d" % (path, len(entries), reset))
    print("Open every current PNG; set viewed=true, checks to pass/not_applicable, reviewer and reviewed_at only after actual review.")
    return 0


def iter_layouts(prs):
    for master_index, master in enumerate(prs.slide_masters):
        for layout_index, layout in enumerate(master.slide_layouts):
            yield master_index, layout_index, master, layout


def find_layout(prs, specification):
    matches = []
    for master_index, layout_index, master, layout in iter_layouts(prs):
        qualified = "%s::%s" % (master.name, layout.name)
        partname = str(layout.part.partname)
        if specification in (layout.name, qualified, partname, partname.lstrip("/")):
            matches.append((master_index, layout_index, master, layout))
    if not matches:
        available = sorted({"%s::%s" % (master.name, layout.name)
                            for _, _, master, layout in iter_layouts(prs)})
        raise DeckError("layout %r not found; available: %s" % (specification, ", ".join(available)))
    name_matches = [entry for entry in matches if specification == entry[3].name]
    if "::" not in specification and not specification.startswith(("/", "ppt/")) and len(name_matches) > 1:
        raise DeckError("layout name %r is ambiguous across masters; use Master::Layout" % specification)
    return matches[0][3]


def slot_value(slide_definition, key, item_id=None):
    slots = slide_definition.get("slots", {})
    if item_id is not None:
        group = slots.get(key, {})
        if isinstance(group, dict) and item_id in group:
            return group[item_id]
        return None
    return slots.get(key)


def shape_by_id(slide, shape_id):
    for shape in slide.shapes:
        if shape.shape_id == shape_id:
            return shape
    raise DeckError("shape_id %r not found on slide" % shape_id)


def resolve_text_target(slide, specification, placeholder_types, label, required=True):
    if isinstance(specification, int) and not isinstance(specification, bool):
        specification = {"placeholder_idx": specification}
    if isinstance(specification, dict):
        if "placeholder_idx" in specification and "shape_id" in specification:
            raise DeckError("%s slot cannot set both placeholder_idx and shape_id" % label)
        shape = None
        if "shape_id" in specification:
            shape = shape_by_id(slide, specification["shape_id"])
        elif "placeholder_idx" in specification:
            try:
                shape = slide.placeholders[specification["placeholder_idx"]]
            except KeyError as exc:
                raise DeckError("%s placeholder_idx %r is missing" %
                                (label, specification["placeholder_idx"])) from exc
        if shape is not None:
            if not shape.has_text_frame:
                raise DeckError("%s target shape has no editable text frame" % label)
            return shape
    if specification is not None and not isinstance(specification, dict):
        raise DeckError("%s slot must be placeholder_idx integer or an object" % label)
    for shape in slide.placeholders:
        if shape.placeholder_format.type in placeholder_types:
            if not shape.has_text_frame:
                raise DeckError("%s placeholder has no text frame" % label)
            return shape
    if required:
        raise DeckError("%s requires an existing title/body/subtitle placeholder of types %s" %
                        (label, [str(x) for x in placeholder_types]))
    return None


def set_single_text(shape, text):
    frame = shape.text_frame
    frame.clear()
    paragraph = frame.paragraphs[0]
    paragraph.text = text


def set_bullets(shape, items, bullets=True):
    etree = require_lxml()
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    # clear() retains paragraph-level default character properties on the first
    # paragraph.  Added paragraphs otherwise fall back to the master's potentially
    # much larger defaults.  Clone those existing template properties rather than
    # imposing a font family or size; level and bullet style remain item-specific.
    first_p_pr = frame.paragraphs[0]._p.pPr
    inherited_p_pr = copy.deepcopy(first_p_pr) if first_p_pr is not None else None
    for index, item in enumerate(items):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        if index and inherited_p_pr is not None:
            paragraph._p.insert(0, copy.deepcopy(inherited_p_pr))
        paragraph.text = item["text"]
        paragraph.level = item.get("level", 0)
        p_pr = paragraph._p.get_or_add_pPr()
        for child in list(p_pr):
            if child.tag.endswith("}buNone") or child.tag.endswith("}buChar") or child.tag.endswith("}buAutoNum"):
                p_pr.remove(child)
        bullet_tag = "buChar" if bullets else "buNone"
        bullet = etree.SubElement(p_pr, "{http://schemas.openxmlformats.org/drawingml/2006/main}" + bullet_tag)
        if bullets:
            bullet.set("char", "•")


def mark_shape(shape, name, metadata):
    shape.name = name
    nodes = shape._element.xpath(".//*[local-name()='cNvPr']")
    if nodes:
        nodes[0].set("descr", json_identity(metadata))


def emu_box(box, slide_width, slide_height, util):
    left, top, width, height = box
    return (util.Emu(round(left * slide_width)), util.Emu(round(top * slide_height)),
            util.Emu(round(width * slide_width)), util.Emu(round(height * slide_height)))


def slot_box(specification):
    if isinstance(specification, dict) and specification.get("box") is not None:
        return normalized_box(specification["box"], "slot.box")
    return None


def apply_slot_box(shape, specification, prs, util):
    box = slot_box(specification)
    if box is None:
        return None
    values = emu_box(box, prs.slide_width, prs.slide_height, util)
    # Set every coordinate so inherited placeholder geometry cannot zero x/cx.
    shape.left, shape.top = values[0], values[1]
    shape.width, shape.height = values[2], values[3]
    return box


def default_claim_box(title_shape, body_shapes, slide_width, slide_height):
    left = int(title_shape.left)
    top = int(title_shape.top + title_shape.height)
    width = int(title_shape.width)
    height = int(min(0.72 * 914400, slide_height * 0.10))
    height = max(height, int(0.35 * 914400))
    for body in body_shapes:
        if int(body.top) < top + height and int(body.top + body.height) > top:
            new_top = top + height + int(0.05 * 914400)
            old_bottom = int(body.top + body.height)
            if old_bottom - new_top < int(0.6 * 914400):
                raise DeckError("insufficient room for independent claim between title and body; provide slots.claim.box")
            # Placeholder geometry may be inherited (no a:xfrm).  Setting only
            # top/height would otherwise materialize x=0 and cx=0 in python-pptx.
            inherited = shape_box(body)
            body.left, body.top = inherited[0], inherited[1]
            body.width, body.height = inherited[2], inherited[3]
            body.top = new_top
            body.height = old_bottom - new_top
    if top + height > slide_height:
        raise DeckError("title leaves no room for claim; provide slots.claim.box")
    return [left / slide_width, top / slide_height, width / slide_width, height / slide_height]


def add_claim(slide, slide_definition, title_shape, body_shapes, prs, util):
    text = slide_definition.get("claim", "")
    if not is_nonempty(text):
        return None, None
    slide_id = slide_definition["slide_id"]
    specification = slot_value(slide_definition, "claim")
    existing = resolve_text_target(slide, specification, (), slide_id + ".claim", required=False) if specification else None
    if existing is not None:
        if existing.shape_id == title_shape.shape_id or existing.shape_id in {shape.shape_id for shape in body_shapes}:
            raise DeckError("claim must be independent from title/body/subtitle slots")
        explicit_box = apply_slot_box(existing, specification, prs, util)
        set_single_text(existing, text)
        return existing, explicit_box
    box = slot_box(specification) or default_claim_box(
        title_shape, body_shapes, prs.slide_width, prs.slide_height)
    left, top, width, height = emu_box(box, prs.slide_width, prs.slide_height, util)
    shape = slide.shapes.add_textbox(left, top, width, height)
    mark_shape(shape, CLAIM_PREFIX + slide_id, {
        "kind": "claim", "slide_id": slide_id,
        "evidence_ids": slide_definition["claim_evidence_ids"],
    })
    set_single_text(shape, text)
    shape.text_frame.word_wrap = True
    for paragraph in shape.text_frame.paragraphs:
        for run in paragraph.runs:
            run.font.size = util.Pt(16)
            run.font.bold = True
    return shape, box


def remove_shape(shape):
    element = shape._element
    element.getparent().remove(element)


def add_caption(slide, visual, box, prs, util):
    caption = visual.get("caption", "")
    if not is_nonempty(caption):
        return None, box
    left, top, width, height = box
    caption_height = min(int(0.42 * 914400), max(int(0.25 * 914400), int(height * 0.20)))
    if height - caption_height < int(0.3 * 914400):
        raise DeckError("visual %s box is too short for separate caption" % visual["visual_id"])
    image_box = (left, top, width, height - caption_height)
    caption_shape = slide.shapes.add_textbox(left, top + height - caption_height, width, caption_height)
    mark_shape(caption_shape, CAPTION_PREFIX + visual["visual_id"], {
        "kind": "caption", "visual_id": visual["visual_id"],
        "evidence_ids": visual["evidence_ids"],
    })
    set_single_text(caption_shape, caption)
    caption_shape.text_frame.word_wrap = True
    caption_shape.text_frame.margin_top = util.Pt(2)
    caption_shape.text_frame.margin_bottom = util.Pt(1)
    for paragraph in caption_shape.text_frame.paragraphs:
        for run in paragraph.runs:
            run.font.size = util.Pt(12)
    return caption_shape, image_box


def crop_edge_metrics(image_path):
    """Measure ink touching each crop edge with Pillow only.

    A crop that still shows a figure/table inside its frame normally leaves a
    small blank margin.  Dark pixels in the outer 1% band are a deterministic
    signal that content may have been cut off by the crop rectangle.  This is a
    heuristic and never proves that a figure is complete.
    """
    Image = require_pillow()
    with Image.open(image_path) as image:
        image.load()
        luminance = image.convert("L")
        width, height = luminance.size
        band = max(1, int(round(min(width, height) * CROP_EDGE_BAND_RATIO)))
        pixels = luminance.load()

        def column_fraction(x_positions, y_positions):
            total = 0
            ink = 0
            for y in y_positions:
                for x in x_positions:
                    total += 1
                    if pixels[x, y] < CROP_EDGE_INK_LEVEL:
                        ink += 1
            return ink / max(1, total)

        fractions = {
            "top": column_fraction(range(width), range(band)),
            "bottom": column_fraction(range(width), range(height - band, height)),
            "left": column_fraction(range(band), range(height)),
            "right": column_fraction(range(width - band, width), range(height)),
        }
    return {
        "image_size": [width, height],
        "band_pixels": band,
        "ink_level": CROP_EDGE_INK_LEVEL,
        "ink_fraction": {edge: round(value, 4) for edge, value in fractions.items()},
    }


def evaluate_crop_edges(metrics, slide_id, visual_id, issues):
    """Raise deterministic audit findings from crop_edge_metrics output."""
    fractions = metrics.get("ink_fraction", {}) if isinstance(metrics, dict) else {}
    severe = sorted(edge for edge, value in fractions.items() if value >= CROP_EDGE_ERROR_FRACTION)
    near = sorted(edge for edge, value in fractions.items()
                  if CROP_EDGE_WARN_FRACTION <= value < CROP_EDGE_ERROR_FRACTION)
    if severe:
        issues.error("geometry.crop_edge_content",
                     "source crop ink reaches the %s edge(s) inside the outer %dpx band (max %.1f%%); "
                     "content may be truncated - expand the crop or choose the correct figure/table region" %
                     (", ".join(severe), metrics.get("band_pixels", 0),
                      100 * max(fractions[edge] for edge in severe)),
                     slide_id=slide_id, visual_id=visual_id, edges=severe)
    elif near:
        issues.warning("geometry.crop_edge_near",
                       "source crop ink is close to the %s edge(s) inside the outer %dpx band (max %.1f%%); "
                       "confirm the figure/table is not cut off" %
                       (", ".join(near), metrics.get("band_pixels", 0),
                        100 * max(fractions[edge] for edge in near)),
                       slide_id=slide_id, visual_id=visual_id, edges=near)
    return {"severe_edges": severe, "near_edges": near}


def render_crop(visual, source_path, work, slide_id):
    Image = require_pillow()
    executable = require_executable("pdftoppm")
    asset_dir = Path(work) / "deck-assets" / slide_id
    asset_dir.mkdir(parents=True, exist_ok=True)
    page = visual["pdf_page"]
    with tempfile.TemporaryDirectory(dir=str(asset_dir), prefix=".render-") as temp_dir:
        prefix = Path(temp_dir) / "page"
        command = [executable, "-f", str(page), "-l", str(page), "-singlefile",
                   "-r", "200", "-png", str(source_path), str(prefix)]
        record = run_process(command, timeout=180)
        require_command_success(record, "pdftoppm source_crop")
        rendered = Path(str(prefix) + ".png")
        if not rendered.is_file():
            raise DeckError("pdftoppm returned zero but did not create %s" % rendered)
        with Image.open(rendered) as image:
            image.load()
            width, height = image.size
            left, top, right, bottom = visual["crop"]
            pixels = (int(round(left * width)), int(round(top * height)),
                      int(round(right * width)), int(round(bottom * height)))
            if pixels[2] <= pixels[0] or pixels[3] <= pixels[1]:
                raise DeckError("visual %s normalized crop produced an empty image" % visual["visual_id"])
            cropped = image.crop(pixels)
            destination = asset_dir / (visual["visual_id"] + ".png")
            fd, temporary = tempfile.mkstemp(dir=str(asset_dir), prefix=".crop-", suffix=".png")
            os.close(fd)
            try:
                cropped.save(temporary, format="PNG")
                os.replace(temporary, destination)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
            cropped_size = cropped.size
            cropped.close()
        record.update({"source_pdf": str(source_path), "physical_page": page,
                       "rendered_pixels": [width, height], "crop_pixels": list(pixels),
                       "cropped_pixels": list(cropped_size), "asset": str(destination),
                       "asset_sha256": sha256_file(destination),
                       "crop_edge_ink": crop_edge_metrics(destination)})
        return destination, cropped_size, record


def table_values(visual):
    rows = []
    for row in visual["rows"]:
        rows.append(row if isinstance(row, list) else [row[column] for column in visual["columns"]])
    return rows


def build_one_slide(slide, slide_definition, context, prs, util, work):
    _, enums, _, _ = require_pptx()
    pp = enums.PP_PLACEHOLDER
    slide_id = slide_definition["slide_id"]
    title_spec = slot_value(slide_definition, "title")
    title = resolve_text_target(slide, title_spec, (pp.TITLE, pp.CENTER_TITLE), slide_id + ".title")
    apply_slot_box(title, title_spec, prs, util)
    set_single_text(title, slide_definition["title"])

    body_groups = {}
    body_boxes = {}
    for item in slide_definition["items"]:
        specification = slot_value(slide_definition, "items", item["item_id"])
        if specification is None:
            specification = slot_value(slide_definition, "body")
        candidates = (pp.SUBTITLE,) if slide_definition["narrative_role"] == "cover" and specification is None else (pp.BODY, pp.OBJECT, pp.SUBTITLE)
        target = resolve_text_target(slide, specification, candidates,
                                     slide_id + ".body." + item["item_id"])
        if target.shape_id == title.shape_id:
            raise DeckError("body item %s cannot overwrite the title slot" % item["item_id"])
        requested_box = slot_box(specification)
        if target.shape_id in body_boxes and body_boxes[target.shape_id] != requested_box:
            raise DeckError("items sharing body shape %s cannot request different boxes" % target.shape_id)
        if target.shape_id not in body_boxes:
            apply_slot_box(target, specification, prs, util)
            body_boxes[target.shape_id] = requested_box
        body_groups.setdefault(target.shape_id, (target, []))[1].append(item)
    body_shapes = []
    for target, items in body_groups.values():
        set_bullets(target, items, bullets=slide_definition["narrative_role"] != "cover")
        body_shapes.append(target)
    claim, _ = add_claim(slide, slide_definition, title, body_shapes, prs, util)

    reserved_ids = {title.shape_id} | set(body_groups)
    if claim is not None:
        reserved_ids.add(claim.shape_id)
    visual_records = []
    for visual in slide_definition["visuals"]:
        specification = slot_value(slide_definition, "visuals", visual["visual_id"])
        existing = None
        if isinstance(specification, int) and not isinstance(specification, bool):
            specification = {"placeholder_idx": specification}
        if isinstance(specification, dict) and "shape_id" in specification:
            existing = shape_by_id(slide, specification["shape_id"])
            if existing.shape_id in reserved_ids:
                raise DeckError("visual %s targets a title/body/claim shape already edited" % visual["visual_id"])
        elif isinstance(specification, dict) and "placeholder_idx" in specification:
            try:
                existing = slide.placeholders[specification["placeholder_idx"]]
            except KeyError as exc:
                raise DeckError("visual %s placeholder_idx is missing" % visual["visual_id"]) from exc
            if existing.shape_id in reserved_ids:
                raise DeckError("visual %s targets a title/body/claim placeholder already edited" % visual["visual_id"])
        if existing is not None:
            reserved_ids.add(existing.shape_id)
        left, top, width, height = emu_box(visual["box"], prs.slide_width, prs.slide_height, util)
        box = (int(left), int(top), int(width), int(height))
        caption, content_box = add_caption(slide, visual, box, prs, util)
        left, top, width, height = content_box
        metadata = {
            "kind": visual["kind"], "visual_id": visual["visual_id"], "slide_id": slide_id,
            "source_id": visual["source_id"], "evidence_ids": visual["evidence_ids"],
            "pdf_page": visual.get("pdf_page"), "crop": visual.get("crop"),
            "caption": visual.get("caption"), "limitation": visual.get("limitation"),
        }
        crop_record = None
        if visual["kind"] == "source_crop":
            source_path = context["resolver"].source_path(visual["source_id"])
            if source_path.suffix.lower() != ".pdf":
                raise DeckError("source_crop %s requires a PDF source" % visual["visual_id"])
            asset, pixels, crop_record = render_crop(visual, source_path, work, slide_id)
            if existing is not None:
                remove_shape(existing)
            available_ratio = width / height
            image_ratio = pixels[0] / pixels[1]
            if image_ratio >= available_ratio:
                picture_width = width
                picture_height = int(round(width / image_ratio))
            else:
                picture_height = height
                picture_width = int(round(height * image_ratio))
            picture_left = int(left + (width - picture_width) / 2)
            picture_top = int(top + (height - picture_height) / 2)
            shape = slide.shapes.add_picture(str(asset), picture_left, picture_top,
                                             width=picture_width, height=picture_height)
            metadata.update({"cropped_pixels": list(pixels), "asset_sha256": sha256_file(asset)})
        elif visual["kind"] == "editable_table":
            rows = table_values(visual)
            if existing is not None:
                remove_shape(existing)
            shape = slide.shapes.add_table(len(rows) + 1, len(visual["columns"]),
                                           left, top, width, height)
            for column_index, column in enumerate(visual["columns"]):
                shape.table.cell(0, column_index).text = str(column)
            for row_index, row in enumerate(rows, 1):
                for column_index, value in enumerate(row):
                    shape.table.cell(row_index, column_index).text = "" if value is None else str(value)
            for row in shape.table.rows:
                for cell in row.cells:
                    cell.margin_left = util.Pt(3)
                    cell.margin_right = util.Pt(3)
                    cell.margin_top = util.Pt(2)
                    cell.margin_bottom = util.Pt(2)
                    for paragraph in cell.text_frame.paragraphs:
                        for run in paragraph.runs:
                            run.font.size = util.Pt(12)
            for cell in shape.table.rows[0].cells:
                for paragraph in cell.text_frame.paragraphs:
                    for run in paragraph.runs:
                        run.font.bold = True
        else:
            if existing is not None:
                if not existing.has_text_frame:
                    raise DeckError("editable_text %s explicit target has no text frame" % visual["visual_id"])
                shape = existing
            else:
                shape = slide.shapes.add_textbox(left, top, width, height)
            set_single_text(shape, visual["text"])
            shape.text_frame.word_wrap = True
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    run.font.size = util.Pt(14)
        mark_shape(shape, VISUAL_PREFIX + visual["visual_id"], metadata)
        visual_records.append({"visual_id": visual["visual_id"], "kind": visual["kind"],
                               "shape_id": shape.shape_id,
                               "caption_shape_id": caption.shape_id if caption is not None else None,
                               "crop": crop_record})

    notes_frame = slide.notes_slide.notes_text_frame
    if notes_frame is None:
        raise DeckError("slide %s notes_slide has no notes_text_frame" % slide_id)
    notes_frame.clear()
    for index, note in enumerate(slide_definition["notes"]):
        paragraph = notes_frame.paragraphs[0] if index == 0 else notes_frame.add_paragraph()
        paragraph.text = note["text"]
        evidence_paragraph = notes_frame.add_paragraph()
        evidence_paragraph.text = "Evidence: " + ", ".join(note["evidence_ids"])
    return {"slide_id": slide_id, "title_shape_id": title.shape_id,
            "body_shape_ids": list(body_groups), "claim_shape_id": claim.shape_id if claim else None,
            "visuals": visual_records, "notes_count": len(slide_definition["notes"])}


def command_inspect_deck(args):
    pptx, _, _, _ = require_pptx()
    deck = Path(args.deck).resolve()
    if not deck.is_file():
        raise DeckError("starting deck not found: %s" % deck)
    try:
        prs = pptx.Presentation(str(deck))
    except Exception as exc:
        raise DeckError("cannot open deck %s: %s: %s" % (deck, type(exc).__name__, exc)) from exc
    slides = []
    for index, slide in enumerate(prs.slides, 1):
        slides.append({
            "index": index, "slide_part": str(slide.part.partname),
            "layout": slide.slide_layout.name, "layout_part": str(slide.slide_layout.part.partname),
            "master": slide.slide_layout.slide_master.name,
            "has_notes_slide": slide.has_notes_slide,
            "shapes": [{"shape_id": shape.shape_id, "name": shape.name,
                        "shape_type": str(shape.shape_type),
                        "placeholder_idx": shape.placeholder_format.idx if shape.is_placeholder else None,
                        "placeholder_type": str(shape.placeholder_format.type) if shape.is_placeholder else None,
                        "has_text_frame": shape.has_text_frame,
                        "has_table": shape.has_table,
                        "box": [round(int(shape.left) / prs.slide_width, 6),
                                round(int(shape.top) / prs.slide_height, 6),
                                round(int(shape.width) / prs.slide_width, 6),
                                round(int(shape.height) / prs.slide_height, 6)]} for shape in slide.shapes],
        })
    layouts = [{"master_index": mi, "layout_index": li, "master": master.name,
                "layout": layout.name, "part": str(layout.part.partname),
                "placeholders": [{"idx": shape.placeholder_format.idx,
                                  "type": str(shape.placeholder_format.type),
                                  "name": shape.name} for shape in layout.placeholders]}
               for mi, li, master, layout in iter_layouts(prs)]
    with zipfile.ZipFile(deck) as archive:
        names = sorted(archive.namelist())
    report = {
        "deck": str(deck), "sha256": sha256_file(deck), "bytes": deck.stat().st_size,
        "python_pptx_version": importlib.metadata.version("python-pptx"),
        "slide_width": prs.slide_width, "slide_height": prs.slide_height,
        "slide_count": len(prs.slides), "masters": len(prs.slide_masters),
        "layouts": layouts, "slides": slides, "package_parts": names,
        "special_parts": sorted(special_parts(names)),
    }
    atomic_json(Path(args.work) / "deck-inspection.json", report)
    print("deck=%s slides=%d masters=%d layouts=%d notes=%d special_parts=%d" % (
        deck, len(prs.slides), len(prs.slide_masters), len(layouts),
        sum(1 for slide in slides if slide["has_notes_slide"]), len(report["special_parts"])))
    print("inspection=%s" % (Path(args.work) / "deck-inspection.json"))
    return 0


def command_build(args):
    context = validate_storyboard(args.storyboard, args.input, args.case)
    # Early evidence products are committed before deck opening or PPT failures.
    prepare_outputs(context, args.output)
    pptx, _, _, util = require_pptx()
    deck = Path(args.deck).resolve()
    destination = Path(args.pptx).resolve() if args.pptx else Path(args.output).resolve() / "presentation.pptx"
    if deck == destination:
        raise DeckError("--pptx must not overwrite the original --deck")
    original_hash = sha256_file(deck)
    prs = pptx.Presentation(str(deck))  # Never Presentation() and never a default theme.
    definitions = context["storyboard"]["slides"]
    existing_count = len(prs.slides)
    desired_count = len(definitions)
    if existing_count > desired_count and not context["settings"]["allow_slide_add_remove"]:
        raise DeckError("starting deck has %d slides but storyboard needs %d; deletion requires explicit allow_slide_add_remove=true" %
                        (existing_count, desired_count))
    # Resolve every requested layout before changing any slide.
    requested_layouts = [find_layout(prs, definition["layout"]) for definition in definitions]
    for index in range(min(existing_count, desired_count)):
        actual = prs.slides[index].slide_layout.part.partname
        expected = requested_layouts[index].part.partname
        if actual != expected:
            raise DeckError("existing slide %d uses layout %s, requested %s (%s)" %
                            (index + 1, actual, expected, definitions[index]["layout"]))
    removed = []
    while len(prs.slides) > desired_count:
        index = len(prs.slides) - 1
        slide_id = prs.slides._sldIdLst[index]
        removed.append({"index": index + 1, "rId": slide_id.rId})
        prs.part.drop_rel(slide_id.rId)
        del prs.slides._sldIdLst[index]
    added = []
    while len(prs.slides) < desired_count:
        index = len(prs.slides)
        prs.slides.add_slide(requested_layouts[index])
        added.append({"index": index + 1, "layout": definitions[index]["layout"]})
    if len(prs.slides) != desired_count:
        raise DeckError("final slide count is not exact")
    operations = []
    for slide, definition in zip(prs.slides, definitions):
        operations.append(build_one_slide(slide, definition, context, prs, util, args.work))
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=str(destination.parent), prefix="." + destination.name + ".",
                                    suffix=".pptx")
    os.close(fd)
    committed = False
    try:
        prs.save(temporary)
        with open(temporary, "rb") as handle:
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
        committed = True
    finally:
        if not committed:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
    if sha256_file(deck) != original_hash:
        raise DeckError("original starting deck changed during build")
    report = {
        "created_at": utc_now(), "deck": str(deck), "deck_sha256": original_hash,
        "pptx": str(destination), "pptx_sha256": sha256_file(destination),
        "storyboard_sha256": context["storyboard_sha256"],
        "source_coverage_sha256": context["coverage"]["sha256"], "existing_slides": existing_count,
        "final_slides": desired_count, "removed": removed, "added": added,
        "operations": operations, "warnings": context["issues"].warnings,
    }
    atomic_json(Path(args.work) / "deck-build.json", report)
    print("build complete: pptx=%s slides=%d added=%d removed=%d" %
          (destination, desired_count, len(added), len(removed)))
    return 0


def command_export(args):
    if args.engine != "soffice":
        raise DeckError("only the real soffice export engine is supported")
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True)
    pptx_path = Path(args.pptx).resolve()
    if not pptx_path.is_file():
        raise DeckError("PPTX for export not found: %s" % pptx_path)
    pdf_path = Path(args.pdf).resolve() if args.pdf else output / (pptx_path.stem + ".pdf")
    png_dir = Path(args.png_dir).resolve() if args.png_dir else output / (pptx_path.stem + "-png")
    soffice = require_executable("soffice")
    pdftoppm = require_executable("pdftoppm")
    version = run_process([soffice, "--version"], timeout=30)
    require_command_success(version, "soffice version")
    commands = [version]
    tool_versions = {"soffice": (version.get("stdout") or version.get("stderr") or "").strip()}
    for tool_name in ("pdftoppm", "pdfinfo", "pdffonts", "pdftotext"):
        executable = require_executable(tool_name)
        tool_version = run_process([executable, "-v"], timeout=30)
        require_command_success(tool_version, tool_name + " version")
        commands.append(tool_version)
        tool_versions[tool_name] = (tool_version.get("stdout") or tool_version.get("stderr") or "").strip()
    with tempfile.TemporaryDirectory(dir=str(work), prefix=".export-") as temp:
        temp_dir = Path(temp)
        profile = temp_dir / "lo-profile"
        profile_uri = profile.resolve().as_uri()
        convert = run_process([
            soffice, "-env:UserInstallation=" + profile_uri, "--headless", "--convert-to", "pdf",
            "--outdir", str(temp_dir), str(pptx_path),
        ], timeout=300)
        commands.append(convert)
        require_command_success(convert, "LibreOffice PDF export")
        generated_pdf = temp_dir / (pptx_path.stem + ".pdf")
        if not generated_pdf.is_file() or generated_pdf.stat().st_size == 0:
            raise DeckError("soffice returned zero but produced no non-empty PDF: %s" % generated_pdf)
        atomic_copy(generated_pdf, pdf_path)
        render_prefix = temp_dir / "slide"
        render = run_process([pdftoppm, "-png", "-r", "150", str(pdf_path), str(render_prefix)], timeout=300)
        commands.append(render)
        require_command_success(render, "pdftoppm full-page PNG export")
        generated_pngs = sorted(temp_dir.glob("slide-*.png"), key=lambda p: natural_key(p.name))
        if not generated_pngs:
            raise DeckError("pdftoppm returned zero but produced no PNG pages")
        pypdf = require_pypdf()
        reader = pypdf.PdfReader(str(pdf_path), strict=False)
        if reader.is_encrypted:
            raise DeckError("freshly exported PDF is unexpectedly encrypted")
        if len(generated_pngs) != len(reader.pages):
            raise DeckError("export produced %d PNGs for %d PDF pages" %
                            (len(generated_pngs), len(reader.pages)))
        png_dir.mkdir(parents=True, exist_ok=True)
        final_names = []
        for index, generated in enumerate(generated_pngs, 1):
            final_name = "slide-%04d.png" % index
            atomic_copy(generated, png_dir / final_name)
            final_names.append(final_name)
        for stale in png_dir.glob("slide-*.png"):
            if stale.name not in final_names and stale.is_file():
                stale.unlink()
    png_records = [{"page": index, "file": name,
                    "sha256": sha256_file(png_dir / name)}
                   for index, name in enumerate(final_names, 1)]
    report = {
        "created_at": utc_now(), "engine": "soffice",
        "engine_version": (version.get("stdout") or version.get("stderr") or "").strip(),
        "tool_versions": tool_versions,
        "runtime_versions": {"python": sys.version,
                             "pypdf": importlib.metadata.version("pypdf"),
                             "Pillow": importlib.metadata.version("Pillow"),
                             "lxml": importlib.metadata.version("lxml")},
        "pptx": str(pptx_path), "pptx_sha256": sha256_file(pptx_path),
        "pdf": str(pdf_path), "pdf_sha256": sha256_file(pdf_path),
        "png_dir": str(png_dir), "pngs": png_records, "commands": commands,
        "status": "exported",
    }
    atomic_json(work / "deck-export.json", report)
    print("export complete: pdf=%s png_dir=%s pages=%d" % (pdf_path, png_dir, len(final_names)))
    return 0


def natural_key(text):
    return tuple(int(piece) if piece.isdigit() else piece.lower()
                 for piece in re.split(r"(\d+)", text))


def special_parts(names):
    result = set()
    exact_names = {"vbaproject.bin", "commentauthors.xml", "handoutmaster.xml"}
    for name in names:
        if name.endswith("/") or name.endswith(".rels"):
            continue
        lower = name.lower()
        base = PurePosixPath(lower).name
        prefixes = (
            "ppt/notesslides/", "ppt/notesmasters/", "ppt/charts/", "ppt/diagrams/",
            "ppt/embeddings/", "ppt/activex/", "ppt/media/", "ppt/comments/",
            "customxml/", "ppt/controls/", "ppt/tags/", "ppt/oleobjects/",
            "ppt/threadedcomments/", "ppt/persons/", "ppt/handoutmasters/", "ppt/fonts/",
            "ppt/printersettings/",
        )
        if lower.startswith(prefixes) or base in exact_names or "vbaproject" in base or "activex" in lower:
            result.add(name)
    return result


def package_inventory(original, new):
    """Persist package-level evidence separately from the overall audit."""
    report = {"original": str(original), "output": str(new),
              "original_sha256": sha256_file(original), "output_sha256": sha256_file(new)}
    with zipfile.ZipFile(original) as before, zipfile.ZipFile(new) as after:
        before_names, after_names = set(before.namelist()), set(after.namelist())
        report["original_part_count"] = len(before_names)
        report["output_part_count"] = len(after_names)
        special = []
        for name in sorted(special_parts(before_names | after_names)):
            old = before.read(name) if name in before_names else None
            new_data = after.read(name) if name in after_names else None
            special.append({"path": name, "in_original": old is not None,
                            "in_output": new_data is not None,
                            "original_sha256": sha256_bytes(old) if old is not None else None,
                            "output_sha256": sha256_bytes(new_data) if new_data is not None else None,
                            "byte_identical": old == new_data if old is not None and new_data is not None else None})
        report["special_parts"] = special
        template = []
        for name in sorted(n for n in before_names if
                           n.startswith(("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")) and
                           n.endswith(".xml")):
            template.append({"path": name, "in_output": name in after_names,
                             "canonically_equal": (canonical_xml(before.read(name)) == canonical_xml(after.read(name)))
                             if name in after_names else False})
        report["template_parts"] = template
    return report


def zip_xml(archive, name, remove_blank=False):
    etree = require_lxml()
    parser = etree.XMLParser(resolve_entities=False, no_network=True,
                             remove_blank_text=remove_blank, recover=False)
    return etree.fromstring(archive.read(name), parser)


def canonical_xml(data):
    etree = require_lxml()
    parser = etree.XMLParser(resolve_entities=False, no_network=True,
                             remove_blank_text=True, recover=False)
    root = etree.fromstring(data, parser)
    return etree.tostring(root, method="c14n", with_comments=True)


def rels_name(part_name):
    return posixpath.join(posixpath.dirname(part_name), "_rels", posixpath.basename(part_name) + ".rels")


def relationship_owner(rels_part_name):
    if rels_part_name == "_rels/.rels":
        return ""
    directory = posixpath.dirname(posixpath.dirname(rels_part_name))
    filename = PurePosixPath(rels_part_name).name
    if not filename.endswith(".rels"):
        raise DeckError("not a relationship part: %s" % rels_part_name)
    return posixpath.join(directory, filename[:-5])


def relationships(archive, part_name):
    name = rels_name(part_name)
    if name not in archive.namelist():
        return []
    root = zip_xml(archive, name)
    result = []
    for rel in root:
        target = rel.get("Target", "")
        mode = rel.get("TargetMode", "Internal")
        resolved = target if mode == "External" else posixpath.normpath(
            posixpath.join(posixpath.dirname(part_name), target)).lstrip("/")
        result.append({"id": rel.get("Id"), "type": rel.get("Type"),
                       "target": target, "resolved_target": resolved, "mode": mode})
    return result


def audit_package(original, new, slide_count, allow_remove, issues):
    if Path(original).resolve() == Path(new).resolve():
        issues.error("package.original_overwritten", "original deck and output PPTX are the same file; preservation cannot be audited")
        return
    try:
        with zipfile.ZipFile(original) as before, zipfile.ZipFile(new) as after:
            before_names, after_names = set(before.namelist()), set(after.namelist())
            if before.testzip() is not None or after.testzip() is not None:
                issues.error("package.crc", "original or output PPTX has a CRC failure")
            for prefix, label in (("ppt/slideMasters/", "master"), ("ppt/slideLayouts/", "layout"),
                                  ("ppt/theme/", "theme")):
                parts = sorted(name for name in before_names if name.startswith(prefix) and name.endswith(".xml"))
                for part in parts:
                    if part not in after_names:
                        issues.error("package.part_lost", "original %s part was lost: %s" % (label, part))
                        continue
                    if canonical_xml(before.read(part)) != canonical_xml(after.read(part)):
                        issues.error("package.template_changed", "original %s XML changed: %s" % (label, part))
                    old_rels = sorted((r["type"], r["resolved_target"], r["mode"]) for r in relationships(before, part))
                    new_rels = sorted((r["type"], r["resolved_target"], r["mode"]) for r in relationships(after, part))
                    if old_rels != new_rels:
                        issues.error("package.template_relationships", "%s relationships changed: %s" % (label, part))
            original_special = special_parts(before_names)
            for part in sorted(original_special):
                if part not in after_names:
                    issues.error("package.special_part_lost", "original special part was lost: %s" % part)
                elif not part.startswith("ppt/notesSlides/") and before.read(part) != after.read(part):
                    issues.error("package.special_part_changed", "binary/special part changed: %s" % part)
            # A surviving but orphaned chart/media/notes/OLE part is not preserved
            # in any useful sense.  Check every original internal special target.
            for rels_part in sorted(name for name in before_names if name.endswith(".rels")):
                owner = relationship_owner(rels_part)
                for rel in relationships(before, owner):
                    if rel["mode"] == "External" or rel["resolved_target"] not in original_special:
                        continue
                    if owner not in after_names:
                        issues.error("package.special_owner_lost", "owner of original special part was lost: %s" % owner)
                        continue
                    new_relationships = relationships(after, owner)
                    identity = (rel["id"], rel["type"], rel["resolved_target"], rel["mode"])
                    if not any(identity == (r["id"], r["type"], r["resolved_target"], r["mode"])
                               for r in new_relationships):
                        issues.error("package.special_relationship_lost",
                                     "relationship to original special part changed/lost: %s -> %s" %
                                     (owner, rel["resolved_target"]))
            slides = sorted((name for name in after_names if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)),
                            key=lambda n: int(re.search(r"\d+", PurePosixPath(n).name).group()))
            for slide_part in slides:
                layout_rels = [r for r in relationships(after, slide_part) if r["type"].endswith("/slideLayout")]
                if len(layout_rels) != 1 or layout_rels[0]["resolved_target"] not in after_names:
                    issues.error("package.slide_layout_broken", "slide lacks one existing layout: %s" % slide_part)
                    continue
                layout_part = layout_rels[0]["resolved_target"]
                master_rels = [r for r in relationships(after, layout_part) if r["type"].endswith("/slideMaster")]
                if len(master_rels) != 1 or master_rels[0]["resolved_target"] not in after_names:
                    issues.error("package.layout_master_broken", "layout lacks one existing master: %s" % layout_part)
                    continue
                master_part = master_rels[0]["resolved_target"]
                theme_rels = [r for r in relationships(after, master_part) if r["type"].endswith("/theme")]
                if len(theme_rels) != 1 or theme_rels[0]["resolved_target"] not in after_names:
                    issues.error("package.master_theme_broken", "master lacks one existing theme: %s" % master_part)
            original_slides = sorted((name for name in before_names if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)),
                                     key=lambda n: int(re.search(r"\d+", PurePosixPath(n).name).group()))
            for old_part in original_slides:
                # Part names, not numeric list position, identify retained slides;
                # presentation order and filename order need not be identical.
                if old_part not in after_names:
                    if not allow_remove:
                        issues.error("package.slide_part_lost", "original slide part was lost: %s" % old_part)
                    continue
                new_part = old_part
                old_root, new_root = zip_xml(before, old_part), zip_xml(after, new_part)
                for local in ("timing", "transition"):
                    old_nodes = old_root.xpath("./*[local-name()=$name]", name=local)
                    new_nodes = new_root.xpath("./*[local-name()=$name]", name=local)
                    etree = require_lxml()
                    old_c14n = etree.tostring(old_nodes[0], method="c14n") if old_nodes else None
                    new_c14n = etree.tostring(new_nodes[0], method="c14n") if new_nodes else None
                    if old_c14n != new_c14n:
                        issues.error("package.slide_behavior_lost", "original slide %s changed/lost" % local,
                                     slide_part=old_part)
                old_layout = [r["resolved_target"] for r in relationships(before, old_part) if r["type"].endswith("/slideLayout")]
                new_layout = [r["resolved_target"] for r in relationships(after, new_part) if r["type"].endswith("/slideLayout")]
                if old_layout != new_layout:
                    issues.error("package.original_slide_layout_changed", "retained original slide changed layout",
                                 slide_part=old_part)
            if len(original_slides) > slide_count and not allow_remove:
                issues.error("package.slides_removed", "original slides were removed without explicit permission")
    except Exception as exc:
        issues.error("package.audit_failed", "%s: %s" % (type(exc).__name__, exc))


def shape_box(shape):
    return (int(shape.left), int(shape.top), int(shape.width), int(shape.height))


def intersection_ratio(first, second):
    left = max(first[0], second[0])
    top = max(first[1], second[1])
    right = min(first[0] + first[2], second[0] + second[2])
    bottom = min(first[1] + first[3], second[1] + second[3])
    if right <= left or bottom <= top:
        return 0.0
    intersection = (right - left) * (bottom - top)
    smaller = max(1, min(first[2] * first[3], second[2] * second[3]))
    return intersection / smaller


def text_display_width(text, font_size):
    width = 0.0
    for char in text:
        if char in "\n\v\r":
            continue
        east = unicodedata.east_asian_width(char)
        width += font_size * (1.0 if east in ("W", "F", "A") else (0.28 if char.isspace() else 0.53))
    return width


def run_font_size(run):
    try:
        return run.font.size.pt if run.font.size is not None else None
    except Exception:
        return None


def estimate_text_frame(shape, is_title, slide_id, issues, util):
    if not shape.has_text_frame or not normalize_text(shape.text):
        return None
    frame = shape.text_frame
    default_size = 28.0 if is_title else 18.0
    width_pt = max(1.0, (int(shape.width) - int(frame.margin_left or 0) - int(frame.margin_right or 0)) / 12700)
    height_pt = max(1.0, (int(shape.height) - int(frame.margin_top or 0) - int(frame.margin_bottom or 0)) / 12700)
    estimated_height = 0.0
    minimum_font = None
    for paragraph in frame.paragraphs:
        sizes = [run_font_size(run) for run in paragraph.runs]
        explicit = [size for size in sizes if size is not None]
        if explicit:
            minimum_font = min(minimum_font, min(explicit)) if minimum_font is not None else min(explicit)
        size = max(explicit) if explicit else default_size
        lines = 0
        for logical_line in re.split(r"[\v\n]", paragraph.text or ""):
            lines += max(1, int(math.ceil(text_display_width(logical_line, size) / width_pt)))
        estimated_height += lines * size * 1.20
        try:
            if paragraph.space_before is not None:
                estimated_height += paragraph.space_before.pt
            if paragraph.space_after is not None:
                estimated_height += paragraph.space_after.pt
        except Exception:
            pass
    if minimum_font is not None:
        if minimum_font < 9:
            issues.error("geometry.font_too_small", "explicit font %.2fpt is below 9pt" % minimum_font,
                         slide_id=slide_id, shape_id=shape.shape_id)
        elif minimum_font < 11:
            issues.warning("geometry.small_font", "explicit font %.2fpt is below 11pt" % minimum_font,
                           slide_id=slide_id, shape_id=shape.shape_id)
    if estimated_height > height_pt * 1.15 + 2:
        issues.error("geometry.text_overflow", "heuristic text height %.1fpt exceeds box %.1fpt" %
                     (estimated_height, height_pt), slide_id=slide_id, shape_id=shape.shape_id)
    elif estimated_height > height_pt + 2:
        issues.warning("geometry.possible_overflow", "heuristic text height %.1fpt approaches/exceeds box %.1fpt" %
                       (estimated_height, height_pt), slide_id=slide_id, shape_id=shape.shape_id)
    if is_title:
        title_width = text_display_width(shape.text, 1.0)
        if title_width > 120:
            issues.error("geometry.long_title", "title display width %.1f is excessive" % title_width,
                         slide_id=slide_id, shape_id=shape.shape_id)
        elif title_width > 80:
            issues.warning("geometry.long_title", "title display width %.1f may require shortening" % title_width,
                           slide_id=slide_id, shape_id=shape.shape_id)
    xml = shape._element.xml
    if "normAutofit" in xml:
        issues.warning("geometry.autofit_shrink", "text uses normAutofit; rendered shrinkage needs visual review",
                       slide_id=slide_id, shape_id=shape.shape_id)
        match = re.search(r"fontScale=\"(\d+)\"", xml)
        if match and int(match.group(1)) < 80000:
            issues.error("geometry.excessive_autofit", "fontScale is below 80%%", slide_id=slide_id,
                         shape_id=shape.shape_id)
    return {"shape_id": shape.shape_id, "estimated_height_pt": round(estimated_height, 2),
            "available_height_pt": round(height_pt, 2), "minimum_explicit_font_pt": minimum_font}


def collect_explicit_fonts(prs, package_path=None):
    """Collect fonts on slides and their master/layout definitions."""
    fonts = set()

    def collect_root(root):
        for node in root.xpath(".//*[local-name()='rPr' or local-name()='defRPr' or local-name()='endParaRPr' or local-name()='buFont']"):
            typeface = node.get("typeface")
            if typeface and not typeface.startswith("+"):
                fonts.add(typeface)
        for node in root.xpath(".//*[local-name()='latin' or local-name()='ea' or local-name()='cs']"):
            typeface = node.get("typeface")
            if typeface and not typeface.startswith("+"):
                fonts.add(typeface)

    for slide in prs.slides:
        collect_root(slide._element)
    if package_path:
        with zipfile.ZipFile(package_path) as archive:
            for name in archive.namelist():
                if re.fullmatch(r"ppt/(?:slideMasters|slideLayouts)/[^/]+\.xml", name):
                    collect_root(zip_xml(archive, name))
    return sorted(fonts)


def collect_theme_fonts(package_path):
    """Read actual theme typefaces; inherited fonts need not appear as slide rPr."""
    fonts = set()
    with zipfile.ZipFile(package_path) as archive:
        for name in archive.namelist():
            if not re.fullmatch(r"ppt/theme/theme\d+\.xml", name):
                continue
            root = zip_xml(archive, name)
            for node in root.xpath(".//*[local-name()='majorFont' or local-name()='minorFont']/*[local-name()='latin' or local-name()='ea' or local-name()='cs']"):
                typeface = node.get("typeface")
                if typeface and not typeface.startswith("+"):
                    fonts.add(typeface)
    return sorted(fonts)


def discover_fonts(requested, issues):
    """Record fontconfig resolution; a fallback is a warning, never silent success."""
    records = []
    fonts = sorted(set(requested))
    if not fonts:
        return records
    executable = shutil.which("fc-match")
    if not executable:
        issues.warning("fonts.discovery_unavailable",
                       "fc-match is unavailable; installed/substituted font state cannot be checked")
        return records
    for font in fonts:
        record = run_process([executable, "-f", "%{family}\\n", font], timeout=30)
        resolved = (record.get("stdout") or "").strip().splitlines()
        actual = resolved[0].strip() if resolved and resolved[0].strip() else None
        entry = {"requested": font, "resolved": actual, "exit_code": record.get("exit_code")}
        records.append(entry)
        wanted = normalized_font_name(font)
        matched = actual and any(normalized_font_name(family) == wanted
                                 for family in actual.split(","))
        if record.get("exit_code") != 0 or not matched:
            issues.warning("fonts.missing_or_substituted",
                           "requested font %r resolves to %r, not an exact installed-family match" %
                           (font, actual), requested_font=font, resolved_font=actual)
    return records


def audit_presentation(original, new, context, issues, work):
    pptx, enums, _, util = require_pptx()
    before = pptx.Presentation(str(original))
    after = pptx.Presentation(str(new))
    if (before.slide_width, before.slide_height) != (after.slide_width, after.slide_height):
        issues.error("deck.size_changed", "slide dimensions differ from the starting deck")
    expected_slides = context["storyboard"]["slides"] if context else []
    if expected_slides and len(after.slides) != len(expected_slides):
        issues.error("deck.slide_count", "output has %d slides, expected exactly %d" %
                     (len(after.slides), len(expected_slides)))
    stats, risks, text_estimates, crop_verifications = [], [], [], []
    for index, slide in enumerate(after.slides):
        definition = expected_slides[index] if index < len(expected_slides) else None
        slide_id = definition["slide_id"] if definition else "page-%d" % (index + 1)
        if definition:
            try:
                expected_layout = find_layout(after, definition["layout"])
                if slide.slide_layout.part.partname != expected_layout.part.partname:
                    issues.error("deck.layout_mismatch", "slide layout does not match storyboard", slide_id=slide_id)
            except Exception as exc:
                issues.error("deck.layout_invalid", str(exc), slide_id=slide_id)
        shapes = list(slide.shapes)
        texts = [shape for shape in shapes if shape.has_text_frame and normalize_text(shape.text)]
        tables = [shape for shape in shapes if shape.has_table]
        pictures = [shape for shape in shapes if
                    shape.shape_type in (enums.MSO_SHAPE_TYPE.PICTURE, enums.MSO_SHAPE_TYPE.LINKED_PICTURE) or
                    hasattr(shape, "image")]
        stats.append({
            "slide_id": slide_id, "text_objects": len(texts), "table_objects": len(tables),
            "picture_objects": len(pictures), "graphic_frames": sum(1 for s in shapes if s._element.tag.endswith("}graphicFrame")),
            "group_objects": sum(1 for s in shapes if s.shape_type == enums.MSO_SHAPE_TYPE.GROUP),
            "editable_text_characters": sum(len(shape.text) for shape in texts) + sum(
                len(cell.text) for table in tables for row in table.table.rows for cell in row.cells),
        })
        for picture in pictures:
            box = shape_box(picture)
            coverage = box[2] * box[3] / max(1, after.slide_width * after.slide_height)
            if coverage >= 0.90:
                original_shape_ids = set()
                if index < len(before.slides):
                    original_shape_ids = {shape.shape_id for shape in before.slides[index].shapes}
                is_new = picture.shape_id not in original_shape_ids
                editable_characters = sum(len(normalize_text(shape.text)) for shape in texts)
                if is_new and not tables and (not texts or editable_characters < 40):
                    issues.error("editability.full_page_image",
                                 "new full-page picture has too little independent editable content (chars=%d)" % editable_characters,
                                 slide_id=slide_id, shape_id=picture.shape_id)
                elif is_new:
                    issues.warning("editability.large_picture", "new picture covers %.1f%% of slide" % (coverage * 100),
                                   slide_id=slide_id, shape_id=picture.shape_id)
            try:
                pixel_width, pixel_height = picture.image.size
                crop = [float(picture.crop_left), float(picture.crop_top),
                        float(picture.crop_right), float(picture.crop_bottom)]
                effective_width = pixel_width * max(0.0001, 1 - crop[0] - crop[2])
                effective_height = pixel_height * max(0.0001, 1 - crop[1] - crop[3])
                source_ratio = effective_width / effective_height
                display_ratio = picture.width / picture.height
                rotation = float(picture.rotation or 0) % 180
                if 45 < rotation < 135:
                    source_ratio = 1 / source_ratio
                if abs(display_ratio / source_ratio - 1) > 0.015:
                    issues.error("geometry.picture_aspect", "picture display ratio %.5f differs from cropped source %.5f" %
                                 (display_ratio, source_ratio), slide_id=slide_id, shape_id=picture.shape_id)
                if any(value > 0.0001 for value in crop):
                    risks.append({"slide_id": slide_id, "shape_id": picture.shape_id,
                                  "kind": "pptx_srcRect_crop", "crop": crop,
                                  "review": "confirm axis labels, legend and caption are not clipped"})
            except Exception as exc:
                issues.warning("geometry.picture_unverified", "cannot verify picture source aspect: %s: %s" %
                               (type(exc).__name__, exc), slide_id=slide_id, shape_id=picture.shape_id)
        title_shape = slide.shapes.title
        title_id = title_shape.shape_id if title_shape is not None else None
        for shape in texts:
            estimate = estimate_text_frame(shape, shape.shape_id == title_id, slide_id, issues, util)
            if estimate:
                text_estimates.append({"slide_id": slide_id, **estimate})
        for table in tables:
            for row_index, row in enumerate(table.table.rows):
                for column_index, cell in enumerate(row.cells):
                    for paragraph in cell.text_frame.paragraphs:
                        for run in paragraph.runs:
                            size = run_font_size(run)
                            if size is not None and size < 9:
                                issues.error("geometry.table_font", "table font %.2fpt is below 9pt" % size,
                                             slide_id=slide_id, shape_id=table.shape_id)
        content_shapes = texts + tables + pictures
        for first_index, first in enumerate(content_shapes):
            first_box = shape_box(first)
            if first_box[0] < -25400 or first_box[1] < -25400 or first_box[0] + first_box[2] > after.slide_width + 25400 or first_box[1] + first_box[3] > after.slide_height + 25400:
                issues.error("geometry.out_of_bounds", "content shape extends outside slide", slide_id=slide_id,
                             shape_id=first.shape_id)
            for second in content_shapes[first_index + 1:]:
                if first in pictures and first.width * first.height >= after.slide_width * after.slide_height * 0.85:
                    continue
                if second in pictures and second.width * second.height >= after.slide_width * after.slide_height * 0.85:
                    continue
                ratio = intersection_ratio(first_box, shape_box(second))
                if ratio <= 0.10:
                    continue
                both_text = first in texts and second in texts
                involves_table = first in tables or second in tables
                involves_picture = first in pictures or second in pictures
                if both_text or involves_table or (involves_picture and ratio > 0.40):
                    issues.error("geometry.overlap", "content shapes overlap %.1f%% of smaller shape" % (ratio * 100),
                                 slide_id=slide_id, shape_ids=[first.shape_id, second.shape_id])
                else:
                    issues.warning("geometry.possible_overlap", "content shapes overlap %.1f%% of smaller shape" %
                                   (ratio * 100), slide_id=slide_id, shape_ids=[first.shape_id, second.shape_id])
        if definition:
            actual_texts = [normalize_text(shape.text) for shape in texts]
            expected_fragments = [definition["title"], definition.get("claim", "")]
            expected_fragments.extend(item["text"] for item in definition["items"])
            expected_fragments.extend(visual.get("caption", "") for visual in definition["visuals"])
            expected_fragments.extend(visual.get("text", "") for visual in definition["visuals"])
            for fragment in expected_fragments:
                if normalize_text(fragment) and not any(normalize_text(fragment) in actual for actual in actual_texts):
                    issues.error("deck.expected_text_missing", "storyboard text is absent from editable output: %s" %
                                 normalize_text(fragment)[:120], slide_id=slide_id)
            for visual in definition["visuals"]:
                name = VISUAL_PREFIX + visual["visual_id"]
                matching = [shape for shape in shapes if shape.name == name]
                if len(matching) != 1:
                    issues.error("deck.visual_missing", "expected one generated visual object named %s" % name,
                                 slide_id=slide_id)
                    continue
                if visual["kind"] == "editable_table":
                    if not matching[0].has_table:
                        issues.error("deck.table_not_editable", "table visual is not a real table", slide_id=slide_id)
                    else:
                        actual_table = matching[0].table
                        expected_table = [[str(column) for column in visual["columns"]]] + [
                            ["" if value is None else str(value) for value in row]
                            for row in table_values(visual)
                        ]
                        actual_values = [[cell.text for cell in row.cells] for row in actual_table.rows]
                        if actual_values != expected_table:
                            issues.error("deck.table_data_changed", "editable table cells differ from evidence-bound storyboard data",
                                         slide_id=slide_id, visual_id=visual["visual_id"])
                if visual["kind"] == "editable_text" and not matching[0].has_text_frame:
                    issues.error("deck.text_not_editable", "editable_text visual has no text frame", slide_id=slide_id)
                if visual["kind"] == "source_crop":
                    if not matching[0].name.startswith(VISUAL_PREFIX):
                        issues.error("deck.crop_identity", "source crop identity is missing", slide_id=slide_id)
                    if not any(shape.name == CAPTION_PREFIX + visual["visual_id"] for shape in texts):
                        issues.error("deck.caption_missing", "source crop caption object is missing", slide_id=slide_id)
                    risks.append({"slide_id": slide_id, "visual_id": visual["visual_id"],
                                  "kind": "source_crop", "pdf_page": visual["pdf_page"],
                                  "crop": visual["crop"], "caption": visual["caption"],
                                  "review": "confirm crop, legend, axis labels and caption against the source"})
                    try:
                        expected_asset, _, verification = render_crop(
                            visual, context["resolver"].source_path(visual["source_id"]), work, slide_id)
                        actual_blob = matching[0].image.blob
                        verification["embedded_sha256"] = sha256_bytes(actual_blob)
                        verification["matches_fresh_source_crop"] = (
                            sha256_bytes(actual_blob) == sha256_file(expected_asset))
                        crop_verifications.append(verification)
                        if not verification["matches_fresh_source_crop"]:
                            issues.error("deck.crop_content_changed",
                                         "embedded picture is not the fresh pdftoppm/Pillow crop of the bound source page",
                                         slide_id=slide_id, visual_id=visual["visual_id"])
                        edge_metrics = verification.get("crop_edge_ink")
                        if edge_metrics:
                            verification["crop_edge_review"] = evaluate_crop_edges(
                                edge_metrics, slide_id, visual["visual_id"], issues)
                    except Exception as exc:
                        issues.error("deck.crop_unverified", "cannot independently reproduce source crop: %s: %s" %
                                     (type(exc).__name__, exc), slide_id=slide_id, visual_id=visual["visual_id"])
                    crop_area = (visual["crop"][2] - visual["crop"][0]) * (visual["crop"][3] - visual["crop"][1])
                    if crop_area > 0.95:
                        issues.warning("geometry.near_full_page_crop", "crop covers %.1f%% of source page" %
                                       (crop_area * 100), slide_id=slide_id)
            if not slide.has_notes_slide:
                issues.error("notes.missing", "slide has no notesSlide", slide_id=slide_id)
            else:
                frame = slide.notes_slide.notes_text_frame
                notes_text = frame.text if frame is not None else ""
                if not normalize_text(notes_text):
                    issues.error("notes.empty", "notes_text_frame is empty", slide_id=slide_id)
                for note in definition["notes"]:
                    if normalize_text(note["text"]) not in normalize_text(notes_text):
                        issues.error("notes.expected_missing", "storyboard note is absent from notes_text_frame",
                                     slide_id=slide_id, note_id=note["note_id"])
                actual_note_paragraphs = [] if frame is None else [
                    paragraph.text for paragraph in frame.paragraphs
                    if normalize_text(paragraph.text) and not normalize_text(paragraph.text).startswith("Evidence:")
                ]
                check_copying(actual_note_paragraphs, [shape.text for shape in texts], slide_id, issues)
    return {"slides": stats, "text_estimates": text_estimates, "crop_caption_risks": risks,
            "source_crop_verifications": crop_verifications,
            "slide_dimensions_emu": [after.slide_width, after.slide_height],
            "explicit_fonts": collect_explicit_fonts(after, new),
            "theme_fonts": collect_theme_fonts(new)}


def parse_pdffonts(output):
    records = []
    lines = output.splitlines()
    for line in lines[2:]:
        if not line.strip() or set(line.strip()) <= {"-", " "}:
            continue
        tokens = line.split()
        if len(tokens) < 8:
            continue
        try:
            records.append({
                "name": tokens[0], "type": " ".join(tokens[1:-6]), "encoding": tokens[-6],
                "embedded": tokens[-5], "subset": tokens[-4], "unicode": tokens[-3],
                "object_id": tokens[-2:],
            })
        except Exception:
            continue
    return records


def normalized_font_name(name):
    name = re.sub(r"^[A-Z]{6}\+", "", name)
    return re.sub(r"[^a-z0-9]", "", name.lower())


def font_substitutions(requested, pdf_fonts):
    actual = {normalized_font_name(record["name"]): record["name"] for record in pdf_fonts}
    substitutions = []
    for font in requested:
        wanted = normalized_font_name(font)
        if not wanted:
            continue
        if any(wanted in name or name.startswith(wanted) for name in actual):
            continue
        known_aliases = {
            "calibri": ("carlito",), "arial": ("liberationsans", "arialmt"),
            "cambria": ("caladea",), "timesnewroman": ("liberationserif",),
            "courier new": ("liberationmono",),
        }
        aliases = known_aliases.get(font.lower(), ())
        matched = [actual[name] for name in actual if any(alias in name for alias in aliases)]
        substitutions.append({"requested": font, "possible_actual": matched or sorted(set(actual.values())),
                              "certainty": "possible_not_proven_by_pdffonts"})
    return substitutions


def audit_formula_layout(pdf_path, page_count, issues):
    """Inspect actual PDF layout text for operator-final formula line wraps."""
    executable = require_executable("pdftotext")
    command = run_process([executable, "-layout", str(pdf_path), "-"], timeout=60)
    report = {"command": command, "pages": []}
    if command.get("exit_code") != 0:
        issues.error("pdf.text_layout_failed", "pdftotext -layout failed; formula wrapping cannot be audited")
        return report
    pages = (command.get("stdout") or "").split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    if page_count is not None and len(pages) != page_count:
        issues.error("pdf.text_layout_pages", "pdftotext returned %d text pages, expected %d" % (len(pages), page_count))
    for index, page in enumerate(pages, 1):
        findings = []
        for line in page.splitlines():
            if formula_wrap_error(line):
                finding = {"page": index, "line": line.strip()[:240]}
                findings.append(finding)
                issues.error("formula.wrap", "rendered formula line ends immediately after an operator: %s" % line.strip()[:160], page=index)
        report["pages"].append({"page": index, "operator_final_formula_lines": findings})
    return report


def audit_pdf_png(args, context, presentation_report, issues):
    pypdf = require_pypdf()
    Image = require_pillow()
    pdf_path, png_dir = Path(args.pdf).resolve(), Path(args.png_dir).resolve()
    result = {"commands": [], "pdf": str(pdf_path), "png_dir": str(png_dir)}
    page_count = None
    try:
        reader = pypdf.PdfReader(str(pdf_path), strict=False)
        result["encrypted"] = bool(reader.is_encrypted)
        if reader.is_encrypted:
            issues.error("pdf.encrypted", "exported PDF is encrypted")
        else:
            page_count = len(reader.pages)
            result["page_count"] = page_count
            if context and page_count != len(context["storyboard"]["slides"]):
                issues.error("pdf.page_count", "PDF has %d pages, expected %d" %
                             (page_count, len(context["storyboard"]["slides"])))
            # Force page-object access to catch late reference errors.
            for page in reader.pages:
                _ = page.mediabox
    except Exception as exc:
        issues.error("pdf.unopenable", "%s: %s" % (type(exc).__name__, exc))
    pdfinfo = require_executable("pdfinfo")
    info = run_process([pdfinfo, str(pdf_path)], timeout=60)
    result["commands"].append(info)
    if info.get("exit_code") != 0:
        issues.error("pdfinfo.failed", "pdfinfo failed; see command record")
    else:
        result["pdfinfo"] = dict(line.split(":", 1) for line in info["stdout"].splitlines() if ":" in line)
        try:
            info_pages = int(result["pdfinfo"].get("Pages", "").strip())
            if page_count is not None and info_pages != page_count:
                issues.error("pdf.page_count_disagreement", "pdfinfo reports %d pages but pypdf reports %d" %
                             (info_pages, page_count))
        except (TypeError, ValueError):
            issues.error("pdfinfo.page_count_missing", "pdfinfo did not report a parseable Pages value")
    pdffonts = require_executable("pdffonts")
    fonts = run_process([pdffonts, str(pdf_path)], timeout=60)
    result["commands"].append(fonts)
    if fonts.get("exit_code") != 0:
        issues.error("pdffonts.failed", "pdffonts failed; see command record")
        font_records = []
    else:
        font_records = parse_pdffonts(fonts["stdout"])
    result["fonts"] = font_records
    substitutions = font_substitutions(presentation_report.get("explicit_fonts", []), font_records)
    result["possible_font_substitutions"] = substitutions
    discovery = discover_fonts(presentation_report.get("explicit_fonts", []) +
                               presentation_report.get("theme_fonts", []), issues)
    result["font_discovery"] = discovery
    for substitution in substitutions:
        issues.warning("fonts.possible_substitution", "requested font %s is not visibly matched in PDF; pdffonts subset flag is not substitution proof" %
                       substitution["requested"])
    for record in font_records:
        if record.get("embedded") != "yes":
            issues.warning("fonts.not_embedded", "PDF font %s is not embedded" % record.get("name"))
    result["formula_layout"] = audit_formula_layout(pdf_path, page_count, issues)

    pngs = sorted((path for path in png_dir.glob("*.png") if path.is_file()),
                  key=lambda p: natural_key(p.name)) if png_dir.is_dir() else []
    if page_count is not None and len(pngs) != page_count:
        issues.error("png.count", "PNG directory has %d PNGs, PDF has %d pages" % (len(pngs), page_count))
    dimensions, png_records = [], []
    for index, path in enumerate(pngs, 1):
        try:
            with Image.open(path) as image:
                image.load()
                dimensions.append(image.size)
                record = {"page": index, "file": path.name, "width": image.size[0],
                          "height": image.size[1], "sha256": sha256_file(path)}
                png_records.append(record)
        except Exception as exc:
            issues.error("png.unopenable", "%s: %s: %s" % (path, type(exc).__name__, exc))
    if dimensions and len(set(dimensions)) > 1:
        issues.warning("png.dimensions_vary", "full-page PNG dimensions vary: %s" % sorted(set(dimensions)))
    slide_dimensions = presentation_report.get("slide_dimensions_emu")
    if slide_dimensions and slide_dimensions[0] and slide_dimensions[1]:
        slide_ratio = slide_dimensions[0] / slide_dimensions[1]
        for record in png_records:
            png_ratio = record["width"] / record["height"]
            if abs(png_ratio / slide_ratio - 1) > 0.02:
                issues.error("png.aspect_ratio", "page PNG ratio %.5f differs from slide ratio %.5f" %
                             (png_ratio, slide_ratio), page=record["page"])
    result["pngs"] = png_records
    export_manifest_path = Path(args.work) / "deck-export.json"
    if export_manifest_path.is_file():
        try:
            manifest = read_json_object(export_manifest_path, "deck export manifest")
            result["export_manifest"] = manifest
            if manifest.get("pptx_sha256") != sha256_file(args.pptx) or manifest.get("pdf_sha256") != sha256_file(pdf_path):
                issues.error("export.stale_manifest", "deck-export.json hashes do not match current PPTX/PDF")
            declared_pngs = manifest.get("pngs")
            if not isinstance(declared_pngs, list) or [
                    (item.get("file"), item.get("sha256")) for item in declared_pngs if isinstance(item, dict)
            ] != [(item["file"], item["sha256"]) for item in png_records]:
                issues.error("export.stale_pngs", "deck-export.json PNG names/hashes do not match current full-page PNGs")
            if manifest.get("engine_version"):
                result["engine_version"] = manifest["engine_version"]
        except Exception as exc:
            issues.error("export.manifest_invalid", str(exc))
    else:
        issues.warning("export.manifest_missing", "deck-export.json is absent; export provenance is incomplete")
    if "engine_version" not in result:
        soffice = require_executable("soffice")
        version = run_process([soffice, "--version"], timeout=30)
        result["commands"].append(version)
        result["engine_version"] = (version.get("stdout") or version.get("stderr") or "").strip()
    if context:
        target = context["storyboard"]["frozen"]["target_software"]
        engine = result.get("engine_version", "")
        target_name, target_version = str(target["name"]), str(target["version"])
        target_is_lo = any(token in target_name.lower() for token in ("libreoffice", "openoffice", "soffice"))
        version_match = target_is_lo and target_version in engine
        if version_match:
            compatibility = {"status": "verified_export_engine_only", "target": target, "engine": engine}
        else:
            compatibility = {"status": "partial" if target_is_lo else "unverified",
                             "target": target, "engine": engine,
                             "reason": "target name/version is not exactly demonstrated by the actual export engine"}
            issues.warning("compatibility.unverified", "target software compatibility is %s; LibreOffice export cannot certify another target/version" %
                           compatibility["status"])
        result["target_compatibility"] = compatibility
    return result


def check_value_passes(value):
    if value is True:
        return True
    if isinstance(value, str):
        return value.strip().lower() in ("pass", "passed", "ok", "not_applicable", "n/a")
    if isinstance(value, dict):
        status = str(value.get("status", "")).strip().lower()
        return value.get("checked") is True and status in ("pass", "passed", "ok", "not_applicable", "n/a")
    return False


def audit_visual_review(path, required, context, png_records, issues):
    if not path:
        if required:
            issues.error("review.required", "--require-human-review was set but no --visual-review file was supplied")
        else:
            issues.warning("review.not_supplied", "no visual review was supplied; automated audit cannot claim visual completion")
        return {"status": "missing_required" if required else "not_supplied", "authenticated": False}
    try:
        review = read_json_object(path, "visual review")
        if review.get("review_type") != "human":
            message = "visual review is not declared as an identified human review; it cannot support complete status"
            if required:
                issues.error("review.not_human", message)
            else:
                issues.warning("review.not_human", message)
        if not is_nonempty(review.get("reviewer")) or not is_nonempty(review.get("reviewed_at")):
            message = "human review needs reviewer and reviewed_at"
            if required:
                issues.error("review.identity_missing", message)
            else:
                issues.warning("review.identity_missing", message)
        entries = review.get("slides")
        if not isinstance(entries, list):
            raise DeckError("visual review slides must be an array")
        by_id = {}
        for entry in entries:
            if not isinstance(entry, dict) or not is_nonempty(entry.get("slide_id")) or entry["slide_id"] in by_id:
                issues.error("review.slide_identity", "review entries need unique slide_id values")
                continue
            by_id[entry["slide_id"]] = entry
        expected_ids = [slide["slide_id"] for slide in context["storyboard"]["slides"]] if context else ["page-%d" % i for i in range(1, len(png_records) + 1)]
        if len(entries) != len(expected_ids) or set(by_id) != set(expected_ids):
            issues.error("review.page_coverage", "visual review must contain exactly one entry for every current page")
        for index, slide_id in enumerate(expected_ids):
            entry = by_id.get(slide_id)
            if entry is None:
                continue
            if entry.get("viewed") is not True:
                issues.error("review.not_viewed", "review viewed is not true", slide_id=slide_id)
            if index >= len(png_records) or entry.get("png_sha256") != png_records[index]["sha256"]:
                issues.error("review.stale_png", "review PNG hash is not the current page PNG hash", slide_id=slide_id)
            checks = entry.get("checks")
            if not isinstance(checks, dict):
                issues.error("review.checks_missing", "checks object is missing", slide_id=slide_id)
                continue
            for check in REVIEW_CHECKS:
                if check not in checks or not check_value_passes(checks[check]):
                    issues.error("review.check_failed", "review check %s is missing or not passed/checked not_applicable" % check,
                                 slide_id=slide_id)
        review_failed = any(e.get("code", "").startswith("review.") for e in issues.errors)
        review_warning = any(e.get("code", "").startswith("review.") for e in issues.warnings)
        if review_failed:
            review_status = "failed"
        elif review.get("review_type") != "human":
            review_status = "agent_checks_complete_not_human_certified"
        elif review_warning:
            review_status = "declared_partial"
        else:
            review_status = "declared_complete"
        return {"status": review_status,
                "authenticated": False, "review_type": review.get("review_type"),
                "reviewer": review.get("reviewer"), "reviewed_at": review.get("reviewed_at"),
                "source": str(path), "scope": "declared review evidence, not independent proof of attendance"}
    except Exception as exc:
        issues.error("review.invalid", "%s: %s" % (type(exc).__name__, exc))
        return {"status": "invalid", "authenticated": False}


def audit_early_artifacts(args, context, issues):
    if context is None:
        return {"status": "not_auditable"}
    output = Path(args.output)
    paths = {
        "evidence_map": output / "evidence-map.json",
        "speaker_notes": output / "speaker-notes.md",
        "storyboard_snapshot": output / "storyboard.snapshot.json",
        "source_coverage_snapshot": output / "source-coverage.snapshot.json",
    }
    report = {"status": "validated", "files": {}}
    try:
        for label, path in paths.items():
            if not path.is_file():
                issues.error("prepare.artifact_missing", "required early prepare artifact is missing: %s" % path)
                continue
            report["files"][label] = {"path": str(path), "sha256": sha256_file(path)}
        expected_map, expected_notes = build_prepare_documents(context, output)
        if paths["evidence_map"].is_file():
            actual_map = read_json_object(paths["evidence_map"], "evidence map")
            if actual_map != expected_map:
                issues.error("prepare.evidence_map_stale", "evidence-map.json differs from the current validated storyboard/source locators")
        if paths["storyboard_snapshot"].is_file():
            snapshot = read_json_object(paths["storyboard_snapshot"], "storyboard snapshot")
            if snapshot != context["storyboard"]:
                issues.error("prepare.snapshot_stale", "storyboard.snapshot.json differs from the audited storyboard")
        if paths["speaker_notes"].is_file() and paths["speaker_notes"].read_text(encoding="utf-8") != expected_notes:
            issues.error("prepare.speaker_notes_stale", "speaker-notes.md differs from the current storyboard notes/evidence")
        if paths["source_coverage_snapshot"].is_file():
            snapshot = read_json_object(paths["source_coverage_snapshot"], "source coverage snapshot")
            if snapshot != context["coverage"]["document"]:
                issues.error("prepare.source_coverage_stale", "source-coverage.snapshot.json differs from the audited independent inventory")
        build_manifest_path = Path(args.work) / "deck-build.json"
        if not build_manifest_path.is_file():
            issues.error("build.manifest_missing", "deck-build.json is missing; original/output provenance cannot be matched")
        else:
            manifest = read_json_object(build_manifest_path, "deck build manifest")
            report["build_manifest"] = str(build_manifest_path)
            if (manifest.get("storyboard_sha256") != context["storyboard_sha256"] or
                    manifest.get("source_coverage_sha256") != context["coverage"]["sha256"] or
                    manifest.get("deck_sha256") != sha256_file(args.deck) or
                    manifest.get("pptx_sha256") != sha256_file(args.pptx)):
                issues.error("build.stale_manifest", "deck-build.json hashes do not match current storyboard/original/output")
    except Exception as exc:
        issues.error("prepare.audit_failed", "%s: %s" % (type(exc).__name__, exc))
    if issues.errors:
        report["status"] = "failed_or_other_audit_errors"
    return report


def command_audit(args):
    issues = Issues()
    context = None
    try:
        context = validate_storyboard(args.storyboard, args.input, args.case)
        issues.extend(context["issues"])
    except Exception as exc:
        issues.error("storyboard.invalid", "%s: %s" % (type(exc).__name__, exc))
    early_report = audit_early_artifacts(args, context, issues)
    presentation_report = {"slides": [], "explicit_fonts": [], "crop_caption_risks": []}
    try:
        presentation_report = audit_presentation(Path(args.deck).resolve(), Path(args.pptx).resolve(), context, issues, args.work)
    except Exception as exc:
        issues.error("deck.audit_failed", "%s: %s" % (type(exc).__name__, exc))
    allow_remove = context["settings"]["allow_slide_add_remove"] if context else False
    count = len(context["storyboard"]["slides"]) if context else 0
    try:
        original_path, output_path = Path(args.deck).resolve(), Path(args.pptx).resolve()
        audit_package(original_path, output_path, count, allow_remove, issues)
        atomic_json(Path(args.work) / "deck-package.json",
                    package_inventory(original_path, output_path))
    except Exception as exc:
        issues.error("package.audit_failed", "%s: %s" % (type(exc).__name__, exc))
    try:
        render_report = audit_pdf_png(args, context, presentation_report, issues)
    except Exception as exc:
        issues.error("render.audit_failed", "%s: %s" % (type(exc).__name__, exc))
        render_report = {"pngs": [], "commands": []}
    review = audit_visual_review(args.visual_review, args.require_human_review,
                                 context, render_report.get("pngs", []), issues)
    if issues.errors:
        status = "failed"
    elif issues.warnings:
        status = "partial"
    else:
        status = "complete"
    report = {
        "schema_version": "1.0", "created_at": utc_now(), "status": status,
        "case_id": context["storyboard"]["case_id"] if context else None,
        "storyboard_sha256": context["storyboard_sha256"] if context else None,
        "source_coverage_sha256": context["coverage"]["sha256"] if context else None,
        "coverage_summary": ppt_coverage.coverage_summary(context["coverage"], context["coverage_decisions"]) if context else None,
        "original_deck": str(Path(args.deck).resolve()), "pptx": str(Path(args.pptx).resolve()),
        "pptx_sha256": sha256_file(args.pptx) if Path(args.pptx).is_file() else None,
        "timing": {"planned_seconds": context["planned_seconds"] if context else None,
                   "frozen_total_seconds": context["settings"]["total_seconds"] if context else None,
                   "basis": TIMING_BASIS},
        "errors": issues.errors, "warnings": issues.warnings,
        "early_artifacts": early_report,
        "presentation": presentation_report, "render": render_report, "visual_review": review,
        "assurance_scope": "specified deterministic checks and heuristics only; not scientific or target-Office certification",
    }
    atomic_json(Path(args.work) / "deck-audit.json", report)
    print("audit status=%s errors=%d warnings=%d report=%s" %
          (status, len(issues.errors), len(issues.warnings), Path(args.work) / "deck-audit.json"))
    return 1 if issues.errors else 0


def build_parser():
    parser = argparse.ArgumentParser(description="Edit a real starting PPTX with evidence-bound slides and strict audits.")
    parser.add_argument("--version", action="version", version=SCRIPT_VERSION)
    subparsers = parser.add_subparsers(dest="command", required=True)

    def common(subparser):
        subparser.add_argument("--input", default="/input", help="input root (default: /input)")
        subparser.add_argument("--work", default="/app/work", help="work root (default: /app/work)")
        subparser.add_argument("--output", default="/app/output", help="output root (default: /app/output)")

    inspect_parser = subparsers.add_parser("inspect-deck", help="inspect real layouts, placeholders, notes and package parts")
    inspect_parser.add_argument("--deck", required=True)
    common(inspect_parser)
    inspect_parser.set_defaults(handler=command_inspect_deck)

    scaffold = subparsers.add_parser("scaffold", help="write non-answer-bearing storyboard/coverage scaffolds from actual records")
    scaffold.add_argument("--case", default="/input/case.json")
    common(scaffold)
    scaffold.set_defaults(handler=command_scaffold)

    preflight = subparsers.add_parser("check-evidence", help="validate sources/evidence/coverage before writing slides")
    preflight.add_argument("--storyboard", required=True, help="evidence-only JSON root; slides/frozen are not required")
    preflight.add_argument("--case", default="/input/case.json")
    common(preflight)
    preflight.set_defaults(handler=command_check_evidence)

    prepare_parser = subparsers.add_parser("prepare", help="validate evidence first and write map, notes and snapshot")
    prepare_parser.add_argument("--storyboard", required=True)
    prepare_parser.add_argument("--case", default="/input/case.json")
    common(prepare_parser)
    prepare_parser.set_defaults(handler=command_prepare)

    build = subparsers.add_parser("build", help="prepare first, then edit the actual starting deck")
    build.add_argument("--storyboard", required=True)
    build.add_argument("--deck", required=True)
    build.add_argument("--case", default="/input/case.json")
    build.add_argument("--pptx", help="output PPTX (default: OUTPUT/presentation.pptx)")
    common(build)
    build.set_defaults(handler=command_build)

    export = subparsers.add_parser("export", help="really export PDF and every full-page PNG")
    export.add_argument("--pptx", required=True)
    export.add_argument("--engine", required=True, choices=("soffice",))
    export.add_argument("--pdf", help="output PDF (default: OUTPUT/PPTX_STEM.pdf)")
    export.add_argument("--png-dir", help="PNG directory (default: OUTPUT/PPTX_STEM-png)")
    common(export)
    export.set_defaults(handler=command_export)

    review = subparsers.add_parser("review-template", help="create/refresh canonical visual-review entries from current PNG hashes")
    review.add_argument("--storyboard", required=True)
    common(review)
    review.set_defaults(handler=command_review_template)

    audit = subparsers.add_parser("audit", help="audit evidence, OOXML, editability, geometry, rendering and review")
    audit.add_argument("--storyboard", required=True)
    audit.add_argument("--deck", required=True, help="original starting deck")
    audit.add_argument("--pptx", required=True, help="output deck")
    audit.add_argument("--pdf", required=True)
    audit.add_argument("--png-dir", required=True)
    audit.add_argument("--case", default="/input/case.json")
    audit.add_argument("--visual-review")
    audit.add_argument("--require-human-review", action="store_true")
    common(audit)
    audit.set_defaults(handler=command_audit)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except DeckError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    except Exception as exc:
        print("ERROR: unexpected %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
