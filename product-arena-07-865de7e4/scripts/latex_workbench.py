#!/usr/bin/env python3
"""Deterministic LaTeX project inspection, build, audit, and delivery helper.

Standard library only. The agent remains responsible for scientific meaning and edits.
"""
from __future__ import annotations

import argparse
import datetime as dt
import difflib
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.2.0"
TEXT_SUFFIXES = {".tex", ".bib", ".sty", ".cls", ".bst", ".bbx", ".cbx", ".lbx", ".cfg", ".def", ".md", ".txt", ".rnw", ".rtex"}
SKIP_DIRS = {".git", ".svn", ".hg", "node_modules", "__pycache__", ".venv", "venv"}
VERSION_CACHE: dict[tuple[str, tuple[str, ...]], str] = {}
KPSEWHICH_CACHE: dict[tuple[str, str], tuple[bool, str | None]] = {}
FONT_CACHE: dict[str, str] = {}
GRAPHIC_SUFFIXES = ["", ".pdf", ".png", ".jpg", ".jpeg", ".eps", ".eps.gz"]
PROTECTED_RESULT_KEYS = {"case_id", "input_id", "artifacts", "target_artifacts", "changes", "change_records", "build", "build_report", "compile_status"}


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def load_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(read_text(path))
    except (json.JSONDecodeError, OSError):
        return default


def dump_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def relative(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def safe_path(root: Path, name: str) -> Path:
    candidate = (root / name).resolve()
    candidate.relative_to(root.resolve())
    return candidate


def iter_files(root: Path) -> Iterable[Path]:
    if not root.is_dir():
        return
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            rel = path.relative_to(root)
        except ValueError:
            continue
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        yield path


def publishable(path: Path) -> bool:
    # Builds use isolated external directories, so every supplied project file is
    # potentially a source input (.ind, .gls, .toc, and similar files included).
    return path.is_file() and not path.is_symlink()


def strip_comments(text: str) -> str:
    output = []
    for line in text.splitlines(keepends=True):
        cut = None
        for index, char in enumerate(line):
            if char != "%":
                continue
            backslashes = 0
            cursor = index - 1
            while cursor >= 0 and line[cursor] == "\\":
                backslashes += 1
                cursor -= 1
            if backslashes % 2 == 0:
                cut = index
                break
        output.append(line if cut is None else line[:cut] + ("\n" if line.endswith("\n") else ""))
    return "".join(output)


def source_lines(path: Path) -> list[tuple[int, str]]:
    return list(enumerate(strip_comments(read_text(path)).splitlines(), start=1))


def remaining_seconds() -> float | None:
    raw = os.environ.get("LATEX_WORKBENCH_DEADLINE")
    if not raw:
        return None
    try:
        return float(raw) - time.monotonic()
    except ValueError:
        return None


def run_command(command: list[str], cwd: Path | None = None, timeout: float = 30, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    remaining = remaining_seconds()
    if remaining is not None:
        if remaining <= 0:
            return subprocess.CompletedProcess(command, 124, stdout="Global workbench deadline exceeded.")
        timeout = min(timeout, remaining)
    try:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
        try:
            output, _ = process.communicate(timeout=timeout)
            return subprocess.CompletedProcess(command, process.returncode, stdout=output)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            output, _ = process.communicate()
            return subprocess.CompletedProcess(command, 124, stdout=(output or "") + f"\nCommand exceeded {timeout:.1f} seconds; process group terminated.\n")
    except OSError as exc:
        return subprocess.CompletedProcess(command, 127, stdout=f"{type(exc).__name__}: {exc}")


def command_version(command: str, args: list[str] | None = None) -> str:
    arguments = tuple(args or ["--version"])
    key = (command, arguments)
    if key in VERSION_CACHE:
        return VERSION_CACHE[key]
    executable = shutil.which(command)
    if not executable:
        value = "not installed"
    else:
        result = run_command([executable, *arguments], timeout=10)
        value = "\n".join((result.stdout or "").splitlines()[:3]).strip()
    VERSION_CACHE[key] = value
    return value


def tree_hashes(root: Path, only_publishable: bool = True) -> dict[str, str]:
    result = {}
    for path in iter_files(root) or []:
        if only_publishable and not publishable(path):
            continue
        result[relative(path, root)] = sha256(path)
    return result


def fingerprint_hashes(hashes: dict[str, str]) -> str:
    canonical = "".join(f"{name}\0{digest}\n" for name, digest in sorted(hashes.items())).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def tree_fingerprint(root: Path) -> str:
    return fingerprint_hashes(tree_hashes(root))


def copy_input(input_root: Path, project: Path) -> list[str]:
    skipped = []
    for path in iter_files(input_root) or []:
        rel = path.relative_to(input_root)
        if len(rel.parts) == 1 and rel.name in {"case.json", "task.md"}:
            continue
        destination = project / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
    for path in sorted(input_root.rglob("*")) if input_root.is_dir() else []:
        if path.is_symlink():
            skipped.append(path.relative_to(input_root).as_posix())
    return skipped


def main_candidates(project: Path) -> list[dict[str, Any]]:
    candidates = []
    for path in iter_files(project) or []:
        if path.suffix.lower() not in {".tex", ".rtex", ".rnw"}:
            continue
        text = strip_comments(read_text(path))
        score = 0
        reasons = []
        if re.search(r"\\documentclass\s*(?:\[[^]]*\])?\s*\{", text):
            score += 100
            reasons.append("documentclass")
        if re.search(r"\\begin\s*\{document\}", text):
            score += 80
            reasons.append("document environment")
        if re.search(r"\\end\s*\{document\}", text):
            score += 40
        if path.stem.lower() in {"main", "manuscript", "paper", "root", "thesis", "article"}:
            score += 20
            reasons.append("conventional filename")
        if re.search(r"\\documentclass\s*(?:\[[^]]*\])?\s*\{subfiles\}", text):
            score -= 70
        if any(part.lower() in {"backup", "backups", "archive", "old"} for part in path.parts):
            score -= 30
        if score > 0:
            candidates.append({"path": relative(path, project), "score": score, "reasons": reasons})
    return sorted(candidates, key=lambda item: (-item["score"], item["path"]))


def collect_tex_text(project: Path) -> str:
    chunks = []
    for path in iter_files(project) or []:
        if path.suffix.lower() in {".tex", ".sty", ".cls", ".rnw", ".rtex"}:
            chunks.append(strip_comments(read_text(path)))
    return "\n".join(chunks)


def explicit_main_hints(case: dict[str, Any], task_text: str) -> list[dict[str, str]]:
    """Extract only explicitly labelled main-file hints, not every mentioned .tex."""
    hints: list[dict[str, str]] = []

    def add(value: Any, source: str) -> None:
        if not isinstance(value, str):
            return
        value = value.strip().strip("`'\"").strip()
        if Path(value).suffix.lower() not in {".tex", ".rnw", ".rtex"}:
            return
        item = {"hint": value, "source": source}
        if item not in hints:
            hints.append(item)

    for key in ("main", "main_file", "main_tex", "root_file", "entrypoint"):
        add(case.get(key), f"case.{key}")
    for section_name in ("build", "latex", "project"):
        section = case.get(section_name)
        if not isinstance(section, dict):
            continue
        for key in ("main", "main_file", "main_tex", "root_file", "entrypoint"):
            add(section.get(key), f"case.{section_name}.{key}")
        if isinstance(section.get("command"), str):
            try:
                tokens = shlex.split(section["command"])
            except ValueError:
                tokens = []
            for token in tokens:
                add(token, f"case.{section_name}.command")
    path_pattern = r"((?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.(?:tex|rnw|rtex))"
    for pattern, source in (
        (rf"(?i)(?:\b(?:compile|build|typeset)\b|编译)\s+(?:the\s+)?[`'\"]?{path_pattern}", "task compile instruction"),
        (rf"(?i)(?:\bmain(?:\s+(?:file|document))?\b|\broot\s+file\b|\bentrypoint\b|主文件)\s*[:=：]\s*[`'\"]?{path_pattern}", "task main label"),
    ):
        for match in re.finditer(pattern, task_text):
            add(match.group(1), source)
    return hints


def resolve_main_hint(project: Path, hint: str) -> str | None:
    """Resolve an exact path, or a unique basename when the hint has no directory."""
    normalized = hint.replace("\\", "/").removeprefix("./")
    if Path(normalized).is_absolute() or ".." in Path(normalized).parts:
        return None
    try:
        exact = safe_path(project, normalized)
    except ValueError:
        return None
    if exact.is_file():
        return relative(exact, project)
    if "/" in normalized:
        return None
    matches = [relative(path, project) for path in iter_files(project) or [] if path.name == normalized and path.suffix.lower() in {".tex", ".rnw", ".rtex"}]
    return matches[0] if len(matches) == 1 else None


def explicit_engines(case: dict[str, Any], task_text: str) -> list[str]:
    names = {"pdflatex": "pdflatex", "xelatex": "xelatex", "lualatex": "lualatex"}
    found = []
    values = []
    for key in ("engine", "tex_engine", "compiler"):
        if isinstance(case.get(key), str):
            values.append(case[key])
    for section_name in ("build", "latex", "project"):
        section = case.get(section_name)
        if isinstance(section, dict):
            for key in ("engine", "tex_engine", "compiler", "command"):
                if isinstance(section.get(key), str):
                    values.append(section[key])
    values.append(task_text)
    pattern = re.compile(r"(?:latexmk\s+-(?:pdf)?|(?:use|using|compile(?:d|rs?)?(?:\s+with)?|engine\s*[:=]|compiler\s*[:=]|使用|采用|编译器)\s*(?:\*\*)?)(pdflatex|xelatex|lualatex)", re.I)
    for value in values:
        lowered = value.lower()
        for key, canonical in names.items():
            if key in lowered and (value is not task_text or pattern.search(value)):
                found.append(canonical)
        if value is task_text:
            found.extend(names[match.group(1).lower()] for match in pattern.finditer(value))
    return list(dict.fromkeys(found))


def detect_engine_details(project: Path, main: str | None, requested: list[str]) -> tuple[str, dict[str, Any]]:
    """Choose an engine from explicit requests, then the selected root only.

    Unreachable/backup documents must not change the root's engine.  CTEX is
    deliberately absent from the engine-specific patterns because it supports
    pdfLaTeX, XeLaTeX, and LuaLaTeX.
    """
    if len(requested) == 1:
        return requested[0], {"source": "case_or_task", "evidence": requested[0], "confidence": "explicit"}
    main_text = ""
    if main:
        path = safe_path(project, main)
        if path.is_file():
            main_text = read_text(path)[:5000]
    magic = re.search(r"%\s*!\s*TEX\s+(?:program|TS-program)\s*=\s*(pdfLaTeX|XeLaTeX|LuaLaTeX)", main_text, re.I)
    if magic:
        return magic.group(1).lower(), {"source": "root_magic_comment", "evidence": magic.group(0).strip(), "confidence": "explicit"}
    selected = reachable_sources(project, main) if main else []
    text = "\n".join(strip_comments(read_text(path)) for path in selected)
    if re.search(r"\\(?:usepackage|RequirePackage|documentclass)\s*(?:\[[^]]*\])?\s*\{[^}]*(?:luatexja|luacode|luaotfload)[^}]*\}", text, re.I):
        return "lualatex", {"source": "reachable_source", "evidence": "LuaTeX-specific package", "confidence": "inferred"}
    if re.search(r"\\(?:usepackage|RequirePackage|documentclass)\s*(?:\[[^]]*\])?\s*\{[^}]*xeCJK[^}]*\}", text, re.I):
        return "xelatex", {"source": "reachable_source", "evidence": "xeCJK", "confidence": "inferred"}
    if re.search(r"\\(?:usepackage|RequirePackage|documentclass)\s*(?:\[[^]]*\])?\s*\{[^}]*(?:fontspec|unicode-math|polyglossia)[^}]*\}", text, re.I):
        return "xelatex", {"source": "reachable_source", "evidence": "Unicode-engine package; XeLaTeX is the fallback when LuaLaTeX was not requested", "confidence": "heuristic"}
    return "pdflatex", {"source": "default", "evidence": "No conflicting root directive or engine-specific reachable package", "confidence": "default"}


def detect_engine(project: Path, main: str | None, requested: list[str]) -> str:
    return detect_engine_details(project, main, requested)[0]


def find_line(path: Path, pattern: re.Pattern[str]) -> int | None:
    for number, line in source_lines(path):
        if pattern.search(line):
            return number
    return None


def resolve_reference(project: Path, source: Path, value: str, kind: str, graphic_paths: list[str]) -> tuple[bool, str | None]:
    value = value.strip().strip("{}")
    if not value or any(token in value for token in ("\\", "#", "*")):
        return True, None
    candidates = []
    if kind == "input":
        suffixes = ["", ".tex", ".sty", ".cls", ".bib", ".rnw", ".rtex"]
    elif kind == "bibliography":
        suffixes = ["", ".bib"]
    elif kind in {"package", "class"}:
        suffixes = [".sty" if kind == "package" else ".cls", ""]
    else:
        suffixes = GRAPHIC_SUFFIXES
    bases = [source.parent, project]
    if kind == "graphics":
        bases.extend(project / item for item in graphic_paths)
    for base in bases:
        for suffix in suffixes:
            candidate = base / (value + suffix)
            if candidate.is_file():
                return True, relative(candidate, project) if candidate.resolve().is_relative_to(project.resolve()) else str(candidate)
            candidates.append(candidate)
    if kind in {"package", "class"}:
        executable = shutil.which("kpsewhich")
        if executable:
            query = value + (".sty" if kind == "package" else ".cls")
            key = (str(project), query)
            if key not in KPSEWHICH_CACHE:
                result = run_command([executable, query], cwd=project, timeout=5)
                resolved = result.stdout.strip().splitlines()[0] if result.returncode == 0 and result.stdout.strip() else None
                KPSEWHICH_CACHE[key] = (resolved is not None, resolved)
            found, resolved = KPSEWHICH_CACHE[key]
            if found:
                return True, resolved
    return False, None


def reachable_sources(project: Path, main: str | None) -> list[Path]:
    """Return the statically reachable TeX/local macro graph from the selected main."""
    source_suffixes = {".tex", ".sty", ".cls", ".rnw", ".rtex", ".bbl"}
    if not main:
        return [path for path in iter_files(project) or [] if path.suffix.lower() in source_suffixes]
    start = safe_path(project, main)
    if not start.is_file():
        return []
    queue = [start]
    seen: set[Path] = set()
    while queue:
        path = queue.pop(0)
        path = path.resolve()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        text = strip_comments(read_text(path))
        references = [(match.group(1), "input") for match in re.finditer(r"\\(?:input|include|subfile)\s*\{([^}]+)\}", text)]
        references.extend((match.group(1) + match.group(2), "input") for match in re.finditer(r"\\(?:import|subimport)\s*\{([^}]+)\}\s*\{([^}]+)\}", text))
        references.extend((item.strip(), "package") for match in re.finditer(r"\\(?:usepackage|RequirePackage)\s*(?:\[[^]]*\])?\s*\{([^}]+)\}", text) for item in match.group(1).split(","))
        references.extend((match.group(1), "class") for match in re.finditer(r"\\documentclass\s*(?:\[[^]]*\])?\s*\{([^}]+)\}", text))
        for value, kind in references:
            exists, resolved = resolve_reference(project, path, value, kind, [])
            if not exists or not resolved:
                continue
            candidate = Path(resolved)
            if not candidate.is_absolute():
                candidate = project / candidate
            try:
                candidate = candidate.resolve()
                candidate.relative_to(project.resolve())
            except (ValueError, OSError):
                continue
            if candidate.suffix.lower() in source_suffixes and candidate not in seen:
                queue.append(candidate)
    return sorted(seen)


def dependency_inventory(project: Path, main: str | None = None) -> list[dict[str, Any]]:
    issues = []
    patterns = [
        ("input", re.compile(r"\\(?:input|include|subfile)\s*\{([^}]+)\}")),
        ("bibliography", re.compile(r"\\(?:bibliography|addbibresource)\s*(?:\[[^]]*\])?\s*\{([^}]+)\}")),
        ("graphics", re.compile(r"\\includegraphics\s*(?:\[[^]]*\])?\s*\{([^}]+)\}")),
        ("package", re.compile(r"\\(?:usepackage|RequirePackage)\s*(?:\[[^]]*\])?\s*\{([^}]+)\}")),
        ("class", re.compile(r"\\documentclass\s*(?:\[[^]]*\])?\s*\{([^}]+)\}")),
    ]
    selected = reachable_sources(project, main)
    graphic_paths = []
    # latexmk -cd runs from the selected root's directory. Resolve every
    # \graphicspath entry there, including when the root is in a subdirectory.
    graphic_root = safe_path(project, main).parent if main else project
    for selected_path in selected:
        selected_text = strip_comments(read_text(selected_path))
        for declaration in re.finditer(r"\\graphicspath\s*\{((?:\s*\{[^{}]+\})+\s*)\}", selected_text):
            graphic_paths.extend(str((graphic_root / item).resolve()) for item in re.findall(r"\{([^{}]+)\}", declaration.group(1)))
    for path in selected:
        clean_text = strip_comments(read_text(path))
        for number, line in enumerate(clean_text.splitlines(), start=1):
            for kind, pattern in patterns:
                for match in pattern.finditer(line):
                    values = match.group(1).split(",") if kind in {"bibliography", "package"} else [match.group(1)]
                    for raw_value in values:
                        value = raw_value.strip()
                        exists, resolved = resolve_reference(project, path, value, kind, graphic_paths)
                        if not exists:
                            issues.append({"code": "missing_" + kind, "file": relative(path, project), "line": number, "reference": value, "resolved": resolved})
    return issues


def contract_schema(case: dict[str, Any]) -> Any:
    contract = case.get("output_contract", {})
    if isinstance(contract, str):
        try:
            contract = json.loads(contract)
        except json.JSONDecodeError:
            return {}
    if isinstance(contract, dict):
        for key in ("result_json", "result.json"):
            if key in contract and isinstance(contract[key], (dict, list)):
                return contract[key]
    return contract


def contract_fields(case: dict[str, Any]) -> dict[str, Any]:
    schema = contract_schema(case)
    fields: dict[str, Any] = {}
    if isinstance(schema, list):
        for item in schema:
            if isinstance(item, str):
                fields[item] = {}
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                fields[item["name"]] = item
    elif isinstance(schema, dict):
        raw = schema.get("fields")
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, str):
                    fields[item] = {}
                elif isinstance(item, dict) and isinstance(item.get("name"), str):
                    fields[item["name"]] = item
        elif isinstance(raw, dict):
            fields.update(raw)
        properties = schema.get("properties")
        if isinstance(properties, dict):
            fields.update(properties)
        required = schema.get("required")
        if isinstance(required, list):
            for name in required:
                if isinstance(name, str):
                    fields.setdefault(name, {})
        if not fields:
            reserved = {"type", "required", "description", "additionalProperties", "$schema", "title", "examples", "items", "enum"}
            for key, value in schema.items():
                if key not in reserved and isinstance(value, (dict, str)):
                    fields[key] = value if isinstance(value, dict) else {"description": value}
    return fields


def contract_validation_schema(case: dict[str, Any]) -> dict[str, Any]:
    schema = contract_schema(case)
    if isinstance(schema, dict) and any(key in schema for key in ("type", "properties", "required", "additionalProperties", "items", "$ref", "oneOf", "anyOf", "allOf", "not")) and "fields" not in schema:
        value = dict(schema)
        value.setdefault("type", "object")
        properties = dict(value.get("properties", {}))
        for name in value.get("required", []):
            if isinstance(name, str):
                properties.setdefault(name, {})
        # The Harbor runtime requires case_id even when a strict case schema
        # omits it from properties and sets additionalProperties=false.
        properties.setdefault("case_id", {"type": "string"})
        value["properties"] = properties
        return value
    fields = contract_fields(case)
    return {"type": "object", "properties": fields, "required": list(fields)} if fields else {}


def required_contract_fields(case: dict[str, Any]) -> list[str]:
    schema = contract_schema(case)
    if isinstance(schema, dict) and isinstance(schema.get("required"), list):
        return [name for name in schema["required"] if isinstance(name, str)]
    return list(contract_fields(case))


def placeholder(field: dict[str, Any]) -> Any:
    if "default" in field:
        return field["default"]
    field_type = field.get("type")
    if isinstance(field_type, list):
        field_type = next((item for item in field_type if item != "null"), None)
    if field_type == "array":
        return []
    if field_type == "object":
        return {}
    return None


def ensure_contract(result: dict[str, Any], case: dict[str, Any]) -> None:
    fields = contract_fields(case)
    for name in required_contract_fields(case):
        if name not in result:
            result[name] = placeholder(fields.get(name, {}))


def apply_contract_constraints(result: dict[str, Any], case: dict[str, Any]) -> None:
    ensure_contract(result, case)
    schema = contract_validation_schema(case)
    properties = schema.get("properties", {})
    if schema.get("additionalProperties") is False and isinstance(properties, dict):
        for key in list(result):
            if key not in properties and key != "case_id":
                del result[key]


def value_matches_type(value: Any, expected: str) -> bool:
    return {"object": isinstance(value, dict), "array": isinstance(value, list), "string": isinstance(value, str), "boolean": isinstance(value, bool), "null": value is None, "number": isinstance(value, (int, float)) and not isinstance(value, bool), "integer": isinstance(value, int) and not isinstance(value, bool)}.get(expected, True)


def validate_contract_value(value: Any, schema: Any, path: str = "$") -> list[dict[str, Any]]:
    if not isinstance(schema, dict) or not schema:
        return []
    issues = []
    for keyword in ("$ref", "oneOf", "anyOf", "allOf", "not"):
        if keyword in schema:
            issues.append({"code": "unsupported_contract_schema", "field": path, "message": f"{keyword} requires manual schema resolution"})
    expected = schema.get("type")
    expected_types = expected if isinstance(expected, list) else [expected] if isinstance(expected, str) else []
    if expected_types and not any(value_matches_type(value, item) for item in expected_types):
        return issues + [{"code": "contract_type", "field": path, "message": f"Expected type {expected_types}, found {type(value).__name__}"}]
    if "enum" in schema and value not in schema["enum"]:
        issues.append({"code": "contract_enum", "field": path, "message": "Value is not in the allowed enum"})
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                issues.append({"code": "missing_contract_field", "field": f"{path}.{name}", "message": "Required field is absent"})
        if isinstance(properties, dict):
            for name, child in properties.items():
                if name in value:
                    issues.extend(validate_contract_value(value[name], child, f"{path}.{name}"))
        additional = schema.get("additionalProperties", True)
        for name, item in value.items():
            if isinstance(properties, dict) and name in properties:
                continue
            if additional is False:
                issues.append({"code": "additional_contract_field", "field": f"{path}.{name}", "message": "Additional property is forbidden"})
            elif isinstance(additional, dict):
                issues.extend(validate_contract_value(item, additional, f"{path}.{name}"))
    elif isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            issues.append({"code": "contract_min_items", "field": path, "message": f"Expected at least {schema['minItems']} items"})
        if isinstance(schema.get("items"), dict):
            for index, item in enumerate(value):
                issues.extend(validate_contract_value(item, schema["items"], f"{path}[{index}]"))
    elif isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            issues.append({"code": "contract_min_length", "field": path, "message": "String is shorter than minLength"})
        if schema.get("pattern"):
            try:
                if not re.search(schema["pattern"], value):
                    issues.append({"code": "contract_pattern", "field": path, "message": "String does not match the required pattern"})
            except re.error:
                issues.append({"code": "unsupported_contract_schema", "field": path, "message": "Invalid or unsupported regular expression"})
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            issues.append({"code": "contract_minimum", "field": path, "message": "Number is below minimum"})
        if "maximum" in schema and value > schema["maximum"]:
            issues.append({"code": "contract_maximum", "field": path, "message": "Number exceeds maximum"})
    return issues


def load_session(work: Path) -> dict[str, Any]:
    session = load_json(work / "session.json")
    if not isinstance(session, dict):
        raise SystemExit("No initialized session. Run init first.")
    if session.get("deadline_monotonic") is not None:
        os.environ["LATEX_WORKBENCH_DEADLINE"] = str(session["deadline_monotonic"])
    return session


def save_session(work: Path, session: dict[str, Any]) -> None:
    dump_json(work / "session.json", session)


def main_path(session: dict[str, Any]) -> Path | None:
    if not session.get("main"):
        return None
    return safe_path(Path(session["project"]), session["main"])


def artifact_entries(output: Path) -> list[dict[str, Any]]:
    entries = []
    candidates = []
    for name in ("preview.png", "build.log", "build_report.json", "environment.json", "inspection.json", "changes.json", "evidence.json", "audit.json", "artifact_manifest.json", "rebuild.sh"):
        candidates.append(output / name)
    for directory in (output / "manuscript", output / "build-history"):
        for path in iter_files(directory) or []:
            candidates.append(path)
    seen = set()
    for path in candidates:
        if not path.is_file() or path in seen:
            continue
        seen.add(path)
        entries.append({"path": relative(path, output), "bytes": path.stat().st_size, "sha256": sha256(path)})
    return sorted(entries, key=lambda item: item["path"])


def write_rebuild_script(output: Path, session: dict[str, Any]) -> None:
    if not session.get("main"):
        return
    flag = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}[session["engine"]]
    main = session["main"]
    content = f"""#!/bin/sh
# Generated from the actual successful/attempted build configuration.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$ROOT/manuscript"
export LC_ALL="${{LC_ALL:-C.UTF-8}}" TZ="${{TZ:-UTC}}"
export max_print_line=10000 error_line=254 half_error_line=238
exec latexmk -cd {flag} -interaction=nonstopmode -file-line-error -recorder \\
  -outdir="$ROOT/rebuild" {shlex.quote(main)}
"""
    path = output / "rebuild.sh"
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def change_inventory(work: Path, output: Path, session: dict[str, Any]) -> list[dict[str, Any]]:
    project = Path(session["project"])
    original = load_json(work / "original-hashes.json", {})
    current = tree_hashes(project)
    details = load_json(work / "result-details.json", {})
    notes = details.get("change_notes", []) if isinstance(details, dict) else []
    note_by_path = {}
    if isinstance(notes, list):
        for note in notes:
            if isinstance(note, dict) and isinstance(note.get("path"), str):
                note_by_path.setdefault(note["path"].removeprefix("manuscript/"), []).append(note)
    changes = []
    for name in sorted(set(original) | set(current)):
        before = original.get(name)
        after = current.get(name)
        if before == after:
            continue
        entry: dict[str, Any] = {"path": "manuscript/" + name, "change": "added" if before is None else "deleted" if after is None else "modified", "before_sha256": before, "after_sha256": after}
        old_path = work / "original-project" / name
        new_path = project / name
        if old_path.is_file() and new_path.is_file() and new_path.suffix.lower() in TEXT_SUFFIXES:
            old_lines = read_text(old_path).splitlines()
            new_lines = read_text(new_path).splitlines()
            diff = list(difflib.ndiff(old_lines, new_lines))
            entry["lines_added"] = sum(item.startswith("+ ") for item in diff)
            entry["lines_deleted"] = sum(item.startswith("- ") for item in diff)
        matched_notes = note_by_path.get(name, [])
        if matched_notes:
            entry["notes"] = matched_notes
        changes.append(entry)
    dump_json(output / "changes.json", {"generated_at": utc_now(), "method": "SHA-256 file comparison; line counts use difflib.ndiff", "changes": changes})
    return changes


def prune_stale_outputs(output: Path, session: dict[str, Any]) -> None:
    """Never retain a PDF/preview as deliverable evidence after invalidation."""
    if not session.get("main"):
        return
    pdf = output / "manuscript" / Path(session["main"]).with_suffix(".pdf")
    preview = output / "preview.png"
    if not pdf.is_file() and not preview.is_file():
        return
    report = load_json(output / "build_report.json", {})
    current = bool(
        isinstance(report, dict)
        and report.get("status") in {"passed", "passed_with_warnings"}
        and report.get("main") == session.get("main")
        and report.get("engine") == session.get("engine")
        and report.get("source_tree_sha256") == tree_fingerprint(Path(session["project"]))
        and pdf.is_file()
        and report.get("pdf_sha256") == sha256(pdf)
    )
    if not current:
        pdf.unlink(missing_ok=True)
        preview.unlink(missing_ok=True)


def publish(work: Path, output: Path, session: dict[str, Any]) -> None:
    project = Path(session["project"])
    manuscript = output / "manuscript"
    manuscript.mkdir(parents=True, exist_ok=True)
    prune_stale_outputs(output, session)
    previous_path = work / "published-files.json"
    previous = set(load_json(previous_path, []))
    current = set()
    generated_main = Path(session["main"]).with_suffix(".pdf").as_posix() if session.get("main") else None
    for source in iter_files(project) or []:
        if not publishable(source):
            continue
        name = relative(source, project)
        # The delivered main PDF must be the current build product, never a
        # supplied stale PDF copied over it. Other PDF assets remain sources.
        if name == generated_main:
            continue
        current.add(name)
        destination = safe_path(manuscript, name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.is_file() or sha256(source) != sha256(destination):
            shutil.copy2(source, destination)
    for name in sorted(previous - current):
        destination = safe_path(manuscript, name)
        if name != generated_main and destination.is_file():
            destination.unlink()
    dump_json(previous_path, sorted(current))
    change_inventory(work, output, session)
    entries = []
    for path in iter_files(manuscript) or []:
        entries.append({"path": relative(path, output), "bytes": path.stat().st_size, "sha256": sha256(path)})
    dump_json(output / "artifact_manifest.json", {"generated_at": utc_now(), "scope": "Editable manuscript files only; result.json additionally indexes build evidence and previews.", "files": entries})
    write_rebuild_script(output, session)


def deep_merge(target: dict[str, Any], updates: dict[str, Any]) -> None:
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            deep_merge(target[key], value)
        else:
            target[key] = value


def update_result(work: Path, output: Path, session: dict[str, Any], final: bool = False, audit: dict[str, Any] | None = None) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True)
    case = load_json(Path(session["input"]) / "case.json", {})
    result = load_json(output / "result.json", {})
    details = load_json(work / "result-details.json", {})
    if not isinstance(result, dict):
        result = {}
    if not isinstance(details, dict):
        details = {}
    for key, value in details.items():
        if key not in PROTECTED_RESULT_KEYS and key not in {"evidence", "change_notes", "main_result", "status"}:
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                deep_merge(result[key], value)
            else:
                result[key] = value
    case_id = session.get("case_id")
    result["case_id"] = case_id
    if "input_id" in contract_fields(case) or "input_id" in result:
        result["input_id"] = case_id
    main_result: dict[str, Any] = {"manuscript_directory": "manuscript/", "editable": True}
    if session.get("main"):
        main_result["main_tex"] = "manuscript/" + session["main"]
        main_result["pdf"] = "manuscript/" + Path(session["main"]).with_suffix(".pdf").as_posix()
        main_result["engine"] = session["engine"]
    main_result["preview"] = "preview.png"
    if isinstance(details.get("main_result"), dict):
        # Agent-authored summaries are allowed; actual paths and engine stay deterministic.
        for key, value in details["main_result"].items():
            if key not in {"manuscript_directory", "editable", "main_tex", "pdf", "engine", "preview"}:
                main_result[key] = value
    result["main_result"] = main_result
    evidence = details.get("evidence", [])
    result["sources"] = evidence
    result["source_mappings"] = evidence
    result["evidence"] = evidence
    dump_json(output / "evidence.json", evidence)
    uncertainties = details.get("uncertainties", [])
    if not session.get("main"):
        uncertainties = list(uncertainties) if isinstance(uncertainties, list) else []
        uncertainties.append({"item": "No main LaTeX document configured", "blocking": True})
    if case_id is None:
        uncertainties = list(uncertainties) if isinstance(uncertainties, list) else []
        uncertainties.append({"item": "case_id is absent or unreadable in /input/case.json", "blocking": True})
    result["uncertainties"] = uncertainties
    result["uncertainty"] = uncertainties
    result["limitations"] = details.get("limitations", [])
    changes_data = load_json(output / "changes.json", {"changes": []})
    changes = changes_data.get("changes", [])
    result["changes"] = changes
    result["change_records"] = changes
    result["change_notes"] = details.get("change_notes", [])
    report = load_json(output / "build_report.json", {})
    report_keys = ("build_id", "started_at", "finished_at", "main", "engine", "status", "command", "cwd", "source_tree_sha256", "duration_seconds", "returncode", "timed_out", "passes_by_rule", "rule_runs", "engine_log", "recorder_file", "bibliography_log", "pdf", "pdf_sha256", "render_check")
    build_summary = {key: report[key] for key in report_keys if key in report}
    build_summary["error_count"] = len(report.get("errors", []))
    build_summary["warning_count"] = len(report.get("warnings", []))
    build_summary["errors"] = report.get("errors", [])[:30]
    build_summary["warnings"] = report.get("warnings", [])[:30]
    build_summary["full_report"] = "build_report.json"
    build_summary["full_log"] = "build.log"
    result["build"] = build_summary
    report_field = contract_fields(case).get("build_report", {})
    result["build_report"] = build_summary if isinstance(report_field, dict) and report_field.get("type") == "object" else "build_report.json"
    current_fingerprint = tree_fingerprint(Path(session["project"]))
    is_stale = bool(report) and (report.get("source_tree_sha256") != current_fingerprint or report.get("main") != session.get("main") or report.get("engine") != session.get("engine"))
    result["compile_status"] = "stale" if is_stale and report.get("status") in {"passed", "passed_with_warnings"} else report.get("status", "not_run")
    pdf_name = main_result.get("pdf")
    pdf_path = output / pdf_name if pdf_name else None
    pdf_matches = bool(pdf_path and pdf_path.is_file() and report.get("pdf_sha256") == sha256(pdf_path))
    main_result["pdf_current"] = bool(report.get("status") in {"passed", "passed_with_warnings"} and not is_stale and pdf_matches)
    preview_path = output / "preview.png"
    main_result["preview_current"] = bool(main_result["pdf_current"] and preview_path.is_file() and report.get("render_check", {}).get("preview") == "preview.png")
    result["artifacts"] = artifact_entries(output)
    result["target_artifacts"] = result["artifacts"]
    requested_status = details.get("status")
    if not isinstance(requested_status, str):
        requested_status = ""
    if final and audit is not None:
        if requested_status in {"failed", "failure"}:
            result["status"] = "failed"
        elif not audit.get("ready") or requested_status not in {"", "complete"}:
            result["status"] = "partial"
        else:
            result["status"] = "complete"
    else:
        result["status"] = requested_status if requested_status in {"partial", "failed"} else "partial"
    apply_contract_constraints(result, case)
    result["case_id"] = case_id
    dump_json(output / "result.json", result)
    return result


def refresh_inspection(work: Path, output: Path, session: dict[str, Any]) -> None:
    """Keep public configuration/dependency evidence aligned after configure."""
    project = Path(session["project"])
    inspection = load_json(work / "inspection.json", {})
    if not isinstance(inspection, dict):
        inspection = {}
    inspection.update({
        "generated_at": utc_now(),
        "selected_main": session.get("main"),
        "main_explicit": session.get("main_explicit", False),
        "selected_engine": session.get("engine"),
        "engine_detection": session.get("engine_detection", {}),
        "dependency_issues": dependency_inventory(project, session.get("main")),
        "files": [{"path": relative(path, project), "bytes": path.stat().st_size, "sha256": sha256(path)} for path in iter_files(project) or []],
    })
    dump_json(work / "inspection.json", inspection)
    dump_json(output / "inspection.json", inspection)


def command_init(args: argparse.Namespace) -> int:
    input_root = Path(args.input).resolve()
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    session_path = work / "session.json"
    if session_path.is_file():
        session = load_session(work)
        print(json.dumps({"status": "already_initialized", "main": session.get("main"), "engine": session.get("engine"), "result": str(output / "result.json")}, ensure_ascii=False))
        return 0
    case = load_json(input_root / "case.json", {})
    if not isinstance(case, dict):
        case = {}
    case_id = case.get("case_id", case.get("id"))
    deadline = time.monotonic() + args.budget_seconds
    os.environ["LATEX_WORKBENCH_DEADLINE"] = str(deadline)
    details_path = work / "result-details.json"
    if not details_path.exists():
        dump_json(details_path, {"main_result": {}, "evidence": [], "uncertainties": [], "limitations": [], "change_notes": [], "review": {"task_requirements_checked": False, "source_fidelity_checked": False, "rendered_output_checked": False, "evidence_empty_reason": "", "notes": ""}})
    # A real partial result exists before any recursive copy or external command.
    early_result: dict[str, Any] = {"case_id": case_id, "status": "partial", "main_result": {}, "sources": [], "uncertainties": [{"item": "Initialization has not completed", "blocking": True}], "changes": []}
    apply_contract_constraints(early_result, case)
    early_result["case_id"] = case_id
    dump_json(output / "result.json", early_result)
    task_path = input_root / "task.md"
    task_text = read_text(task_path) if task_path.is_file() else ""
    project = work / "project"
    original_project = work / "original-project"
    project.mkdir(parents=True, exist_ok=True)
    original_project.mkdir(parents=True, exist_ok=True)
    skipped_symlinks = copy_input(input_root, project)
    copy_input(input_root, original_project)
    candidates = main_candidates(project)
    main_hints = explicit_main_hints(case, task_text)
    resolved_hints = [{**item, "resolved": resolve_main_hint(project, item["hint"])} for item in main_hints]
    hinted_mains = list(dict.fromkeys(item["resolved"] for item in resolved_hints if item["resolved"]))
    selected = args.main
    main_explicit = bool(selected)
    if selected:
        safe_path(project, selected)
        if not safe_path(project, selected).is_file():
            raise SystemExit(f"Configured main file does not exist: {selected}")
    elif len(hinted_mains) == 1:
        selected = hinted_mains[0]
        main_explicit = True
    elif candidates:
        selected = candidates[0]["path"]
    requested = explicit_engines(case, task_text)
    if args.engine != "auto":
        engine = args.engine
        engine_detection = {"source": "command_line", "evidence": args.engine, "confidence": "explicit"}
    else:
        engine, engine_detection = detect_engine_details(project, selected, requested)
    session = {"tool_version": VERSION, "created_at": utc_now(), "deadline_monotonic": deadline, "input": str(input_root), "work": str(work), "output": str(output), "project": str(project), "case_id": case_id, "main": selected, "main_explicit": main_explicit, "requested_main_hints": resolved_hints, "requested_main_variants": hinted_mains, "engine": engine, "engine_explicit": args.engine != "auto" or len(requested) == 1, "engine_detection": engine_detection, "requested_engines": requested, "task_file_found": task_path.is_file(), "skipped_symlinks": skipped_symlinks}
    save_session(work, session)
    dump_json(work / "original-hashes.json", tree_hashes(original_project))
    inspection = {"generated_at": utc_now(), "case_id": case_id, "task_file": str(task_path) if task_path.is_file() else None, "task_file_found": task_path.is_file(), "main_candidates": candidates, "selected_main": selected, "main_explicit": main_explicit, "requested_main_hints": resolved_hints, "requested_engines": requested, "selected_engine": engine, "engine_detection": engine_detection, "dependency_issues": dependency_inventory(project, selected), "contract_fields": list(contract_fields(case)), "skipped_symlinks": skipped_symlinks, "files": [{"path": relative(path, project), "bytes": path.stat().st_size, "sha256": sha256(path)} for path in iter_files(project) or []]}
    dump_json(work / "inspection.json", inspection)
    dump_json(output / "inspection.json", inspection)
    publish(work, output, session)
    update_result(work, output, session)
    print(json.dumps({"status": "initialized", "case_id": case_id, "main": selected, "engine": engine, "main_candidates": candidates[:5], "dependency_issue_count": len(inspection["dependency_issues"]), "contract_fields": inspection["contract_fields"], "project": str(project), "details_to_complete": str(details_path), "result": str(output / "result.json")}, ensure_ascii=False, indent=2))
    return 0


def command_configure(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    session = load_session(work)
    previous_main = session.get("main")
    previous_engine = session.get("engine")
    if args.main:
        selected = safe_path(Path(session["project"]), args.main)
        if not selected.is_file():
            raise SystemExit(f"Main file does not exist: {args.main}")
        session["main"] = args.main
        session["main_explicit"] = True
    if args.engine != "auto":
        session["engine"] = args.engine
        session["engine_explicit"] = True
        session["engine_detection"] = {"source": "command_line", "evidence": args.engine, "confidence": "explicit"}
    else:
        session["engine"], session["engine_detection"] = detect_engine_details(Path(session["project"]), session.get("main"), session.get("requested_engines", []))
        session["engine_explicit"] = len(session.get("requested_engines", [])) == 1
    if (previous_main, previous_engine) != (session.get("main"), session.get("engine")):
        for old_or_new_main in {previous_main, session.get("main")}:
            if old_or_new_main:
                (output / "manuscript" / Path(old_or_new_main).with_suffix(".pdf")).unlink(missing_ok=True)
        (output / "preview.png").unlink(missing_ok=True)
    save_session(work, session)
    refresh_inspection(work, output, session)
    publish(work, output, session)
    update_result(work, output, session)
    print(json.dumps({"main": session.get("main"), "engine": session["engine"], "engine_detection": session["engine_detection"]}, ensure_ascii=False))
    return 0


def normalize_log_path(raw: str, project: Path, build_dir: Path) -> str:
    value = raw.strip().strip("'\"")
    value = re.sub(r"^\./", "", value)
    candidate = Path(value)
    if candidate.is_absolute():
        for root in (project, build_dir):
            try:
                return relative(candidate, root)
            except ValueError:
                pass
        return value
    return candidate.as_posix()


def classify_error(message: str) -> tuple[str, str]:
    lowered = message.lower()
    rules = [
        ("missing_class", "missing_file", "class file not found"),
        ("missing_package", "missing_file", "package file not found"),
        ("missing_file", "missing_file", "file not found"),
        ("undefined_control_sequence", "syntax_or_macro", "undefined control sequence"),
        ("missing_math_mode", "math_mode", "missing $ inserted"),
        ("double_subscript", "math_syntax", "double subscript"),
        ("double_superscript", "math_syntax", "double superscript"),
        ("runaway_argument", "syntax_or_macro", "runaway argument"),
        ("illegal_unit", "syntax_or_macro", "illegal unit"),
        ("extra_alignment_tab", "table_alignment", "extra alignment tab"),
        ("misplaced_noalign", "table_alignment", "misplaced \\noalign"),
        ("undefined_citation", "citation", "citation") ,
        ("undefined_reference", "cross_reference", "reference") ,
        ("font_not_found", "font_or_engine", "font") ,
        ("emergency_stop", "fatal", "emergency stop"),
        ("no_output_pdf", "fatal", "no output pdf"),
    ]
    if "file `" in lowered or "file '" in lowered:
        if ".cls" in lowered:
            return "missing_class", "missing_file"
        if ".sty" in lowered:
            return "missing_package", "missing_file"
        return "missing_file", "missing_file"
    for code, category, needle in rules:
        if needle in lowered:
            return code, category
    if "not found" in lowered and (".sty" in lowered or ".cls" in lowered):
        return "missing_package" if ".sty" in lowered else "missing_class", "missing_file"
    return "tex_error", "source"


def parse_tex_log(text: str, project: Path, build_dir: Path, default_main: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    errors = []
    warnings = []
    lines = text.splitlines()
    file_stack: list[str | None] = []
    file_line = re.compile(r"^(.*?):(\d+):\s*(.*)$")
    file_pattern = re.compile(r"\(\s*([^()\s]+\.(?:tex|sty|cls|bbx|cbx|def|cfg|ldf|clo|fd|bib|bst))(?:\s|$)", re.I)

    def current_file() -> str:
        return next((item for item in reversed(file_stack) if item), default_main)

    def advance_stack(line: str) -> None:
        cursor = 0
        while cursor < len(line):
            opener = line.find("(", cursor)
            closer = line.find(")", cursor)
            if opener < 0 and closer < 0:
                return
            if opener >= 0 and (closer < 0 or opener < closer):
                if opener > 0 and line[opener - 1] == "\\":
                    cursor = opener + 1
                    continue
                opened = file_pattern.match(line, opener)
                if opened:
                    file_stack.append(normalize_log_path(opened.group(1), project, build_dir))
                    cursor = opened.end()
                else:
                    file_stack.append(None)
                    cursor = opener + 1
            else:
                if closer > 0 and line[closer - 1] == "\\":
                    cursor = closer + 1
                    continue
                if file_stack:
                    file_stack.pop()
                cursor = closer + 1

    for index, line in enumerate(lines):
        advance_stack(line)
        match = file_line.match(line)
        if match and not re.search(r"\b(?:warning|info)\b", match.group(3), re.I):
            message = match.group(3).strip()
            code, category = classify_error(message)
            errors.append({"code": code, "category": category, "file": normalize_log_path(match.group(1), project, build_dir), "line": int(match.group(2)), "message": message})
            continue
        stripped = line.strip()
        if stripped.startswith("!"):
            message = stripped.lstrip("! ").strip()
            context = None
            line_number = None
            for following in lines[index + 1:index + 12]:
                if following.strip().startswith("!"):
                    break
                context_match = re.match(r"l\.(\d+)\s*(.*)", following.strip())
                if context_match:
                    line_number = int(context_match.group(1))
                    context = context_match.group(2).strip()
                    break
            code, category = classify_error(message)
            errors.append({"code": code, "category": category, "file": current_file(), "line": line_number, "message": message, "context": context})
        warning_match = re.search(r"((?:LaTeX|Class|Package)\s+[^:]*Warning:\s*.*)", line)
        overfull = re.search(r"(Overfull|Underfull) \\[hv]box\s*(\([^)]*\))?", line)
        if warning_match:
            message = warning_match.group(1).strip()
            line_number = None
            combined = " ".join(lines[index:index + 3])
            input_line = re.search(r"input line (\d+)", combined)
            if input_line:
                line_number = int(input_line.group(1))
            lowered = message.lower()
            code = "undefined_citation" if "citation" in lowered and "undefined" in lowered else "undefined_reference" if "reference" in lowered and "undefined" in lowered else "rerun" if "rerun" in lowered or "may have changed" in lowered else "latex_warning"
            warnings.append({"code": code, "file": current_file(), "line": line_number, "message": message})
        elif overfull:
            line_number = None
            numbers = re.search(r"lines?\s+(\d+)(?:--(\d+))?", line)
            if numbers:
                line_number = int(numbers.group(1))
            warnings.append({"code": "overfull_box" if overfull.group(1) == "Overfull" else "underfull_box", "file": current_file(), "line": line_number, "message": stripped})

    def deduplicate(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        seen: dict[tuple[Any, ...], int] = {}
        output = []
        for item in items:
            # A missing file is often reported both with and without its source line.
            line_key = None if str(item.get("code", "")).startswith("missing_") else item.get("line")
            key = (item.get("code"), item.get("file"), line_key, item.get("message"))
            if key in seen:
                if item.get("line") is not None and output[seen[key]].get("line") is None:
                    output[seen[key]]["line"] = item["line"]
                continue
            seen[key] = len(output)
            output.append(item)
        return output

    errors = deduplicate(errors)
    warnings = deduplicate(warnings)
    for position, item in enumerate(errors):
        item["role"] = "root_candidate" if position == 0 or item["code"] not in {"emergency_stop", "no_output_pdf", "latexmk_failure"} else "cascade"
        if item["role"] == "cascade":
            item["cascade_of"] = 0
    return errors, warnings


def dependency_versions(build_dir: Path, project: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"texlive_inputs": [], "fonts": [], "project_inputs": []}
    fls_files = sorted(build_dir.glob("*.fls"))
    inputs: list[tuple[str, Path]] = []
    for fls in fls_files:
        recorder_pwd = project
        for line in read_text(fls).splitlines():
            if line.startswith("PWD "):
                raw_pwd = Path(line[4:].strip())
                recorder_pwd = raw_pwd if raw_pwd.is_absolute() else project / raw_pwd
            elif line.startswith("INPUT "):
                inputs.append((line[6:].strip(), recorder_pwd))
    seen = set()
    for raw, recorder_pwd in inputs:
        path = Path(raw)
        if not path.is_absolute():
            path = next((base / path for base in (recorder_pwd, project, build_dir) if (base / path).is_file()), recorder_pwd / path)
        try:
            path = path.resolve()
        except OSError:
            continue
        if not path.is_file() or str(path) in seen:
            continue
        seen.add(str(path))
        try:
            project_rel = relative(path, project)
            result["project_inputs"].append({"path": project_rel, "sha256": sha256(path)})
            continue
        except (ValueError, OSError):
            pass
        suffix = path.suffix.lower()
        if suffix in {".sty", ".cls", ".def", ".cfg", ".bbx", ".cbx", ".lbx", ".bst", ".fd"}:
            declaration = ""
            try:
                head = read_text(path)[:20000]
                match = re.search(r"\\Provides(?:Package|Class|File|ExplPackage|ExplClass|ExplFile)\s*(?:\{[^}]+\})?\s*\[([^]]+)\]", head)
                if match:
                    declaration = match.group(1)
            except OSError:
                pass
            result["texlive_inputs"].append({"path": str(path), "declaration": declaration})
        if suffix in {".ttf", ".otf", ".ttc", ".pfb"}:
            item: dict[str, Any] = {"path": str(path)}
            scanner = shutil.which("fc-scan")
            if scanner:
                if str(path) not in FONT_CACHE:
                    scanned = run_command([scanner, "--format", "%{family}|%{style}|%{fontversion}|%{file}\n", str(path)], timeout=5)
                    FONT_CACHE[str(path)] = scanned.stdout.strip() if scanned.returncode == 0 else ""
                if FONT_CACHE[str(path)]:
                    item["fontconfig"] = FONT_CACHE[str(path)]
            result["fonts"].append(item)
    result["texlive_inputs"] = sorted(result["texlive_inputs"], key=lambda item: item["path"])
    result["fonts"] = sorted(result["fonts"], key=lambda item: item["path"])
    result["project_inputs"] = sorted(result["project_inputs"], key=lambda item: item["path"])
    return result


def write_environment(output: Path, session: dict[str, Any], command: list[str], build_dir: Path, build_id: str, build_env: dict[str, str]) -> None:
    project = Path(session["project"])
    project_files = tree_hashes(project)
    data = {
        "captured_at": utc_now(), "build_id": build_id, "tool_version": VERSION,
        "platform": platform.platform(), "python": platform.python_version(),
        "latexmk": command_version("latexmk"), "pdflatex": command_version("pdflatex"),
        "xelatex": command_version("xelatex"), "lualatex": command_version("lualatex"),
        "bibtex": command_version("bibtex"), "biber": command_version("biber"),
        "command": command, "cwd": str(project), "main": session.get("main"),
        "engine": session["engine"], "engine_detection": session.get("engine_detection", {}),
        "locale": {key: build_env.get(key) for key in ("LC_ALL", "LANG", "TZ", "SOURCE_DATE_EPOCH")},
        "source_tree_sha256": fingerprint_hashes(project_files), "project_files": project_files,
        "dependencies": dependency_versions(build_dir, project),
    }
    dump_json(output / "environment.json", data)


def make_preview(pdf: Path, output: Path, work: Path) -> dict[str, Any]:
    info: dict[str, Any] = {}
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        result = run_command([pdfinfo, str(pdf)], timeout=30)
        info["pdfinfo_returncode"] = result.returncode
        pages = re.search(r"^Pages:\s+(\d+)", result.stdout, re.M)
        if pages:
            info["pages"] = int(pages.group(1))
    renderer = shutil.which("pdftoppm")
    if renderer:
        prefix = output / "preview"
        result = run_command([renderer, "-f", "1", "-singlefile", "-r", "120", "-png", str(pdf), str(prefix)], timeout=60)
        info["preview_returncode"] = result.returncode
        info["preview"] = "preview.png" if (output / "preview.png").is_file() else None
        if result.returncode != 0:
            info["preview_error"] = result.stdout[-1000:]
    else:
        info["preview_error"] = "pdftoppm is not installed"
    extractor = shutil.which("pdftotext")
    if extractor:
        rendered = work / "rendered.txt"
        rendered.unlink(missing_ok=True)
        result = run_command([extractor, "-layout", str(pdf), str(rendered)], timeout=45)
        info["text_extraction_returncode"] = result.returncode
        info["rendered_text"] = str(rendered) if result.returncode == 0 and rendered.is_file() else None
        if result.returncode != 0:
            info["text_extraction_error"] = (result.stdout or "")[-1000:]
    return info


def build_history_number(output: Path) -> int:
    history = output / "build-history"
    numbers = []
    for path in history.glob("build-*.json") if history.is_dir() else []:
        match = re.search(r"(\d+)", path.stem)
        if match:
            numbers.append(int(match.group(1)))
    return max(numbers, default=0) + 1


def command_build(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    session = load_session(work)
    if args.engine != "auto":
        session["engine"] = args.engine
        session["engine_explicit"] = True
        session["engine_detection"] = {"source": "command_line", "evidence": args.engine, "confidence": "explicit"}
        save_session(work, session)
        refresh_inspection(work, output, session)
    # Invalidate every attempt before any early return or external execution.
    # In particular, a failed rebuild must not leave the prior PDF's text behind.
    preview = output / "preview.png"
    preview.unlink(missing_ok=True)
    (work / "rendered.txt").unlink(missing_ok=True)
    if session.get("main"):
        (output / "manuscript" / Path(session["main"]).with_suffix(".pdf")).unlink(missing_ok=True)
    publish(work, output, session)
    number = build_history_number(output)
    history = output / "build-history"
    history.mkdir(parents=True, exist_ok=True)
    main = main_path(session)
    build_id = f"build-{number:03d}"
    report: dict[str, Any] = {"build_id": build_id, "started_at": utc_now(), "tool_version": VERSION, "main": session.get("main"), "engine": session["engine"], "status": "failed", "errors": [], "warnings": []}
    if main is None or not main.is_file():
        report["errors"] = [{"code": "main_not_found", "category": "project_structure", "file": session.get("main"), "line": None, "message": "Configure an existing main .tex file with configure --main."}]
        report["finished_at"] = utc_now()
        dump_json(output / "build_report.json", report)
        dump_json(history / f"{build_id}.json", report)
        update_result(work, output, session)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2
    project = Path(session["project"])
    latexmk = shutil.which("latexmk")
    engine_executable = shutil.which(session["engine"])
    if not latexmk or not engine_executable:
        missing = [name for name, path in (("latexmk", latexmk), (session["engine"], engine_executable)) if not path]
        report["status"] = "blocked"
        report["errors"] = [{"code": "missing_executable", "category": "environment", "file": None, "line": None, "message": "Not installed: " + ", ".join(missing)}]
        report["finished_at"] = utc_now()
        dump_json(output / "build_report.json", report)
        dump_json(history / f"{build_id}.json", report)
        update_result(work, output, session)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2
    # A fresh directory prevents logs and PDFs from another main/configuration
    # from being mistaken for this attempt. Latexmk still performs all needed passes.
    build_dir = work / "build" / build_id
    build_dir.mkdir(parents=True, exist_ok=False)
    flag = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}[session["engine"]]
    command = [latexmk, "-cd", flag, "-interaction=nonstopmode", "-file-line-error", "-recorder"]
    if args.force:
        command.append("-g")
    command.extend([f"-outdir={build_dir}", session["main"]])
    env = os.environ.copy()
    env.update({"LC_ALL": os.environ.get("LC_ALL", "C.UTF-8"), "TZ": os.environ.get("TZ", "UTC"), "max_print_line": "10000", "error_line": "254", "half_error_line": "238"})
    report["command"] = command
    report["cwd"] = str(project)
    report["source_tree_sha256"] = tree_fingerprint(project)
    report["status"] = "in_progress"
    dump_json(output / "build_report.json", report)
    dump_json(history / f"{build_id}.json", report)
    update_result(work, output, session)  # Persist invalidation before external execution.
    write_environment(output, session, command, build_dir, build_id, env)
    start = time.monotonic()
    completed = run_command(command, cwd=project, env=env, timeout=args.timeout)
    returncode = completed.returncode
    build_output = completed.stdout or ""
    timed_out = returncode == 124
    report["duration_seconds"] = round(time.monotonic() - start, 3)
    report["returncode"] = returncode
    report["timed_out"] = timed_out
    report["finished_at"] = utc_now()
    (output / "build.log").write_text(build_output, encoding="utf-8")
    (history / f"{build_id}.log").write_text(build_output, encoding="utf-8")
    log_path = build_dir / (main.stem + ".log")
    log_text = read_text(log_path) if log_path.is_file() else build_output
    errors, warnings = parse_tex_log(log_text, project, build_dir, session["main"])
    stdout_errors, stdout_warnings = parse_tex_log(build_output, project, build_dir, session["main"])
    known = {(item.get("code"), item.get("file"), item.get("line"), item.get("message")) for item in errors}
    if not log_path.is_file() or returncode != 0:
        for item in stdout_errors:
            key = (item.get("code"), item.get("file"), item.get("line"), item.get("message"))
            if key not in known:
                errors.append(item)
                known.add(key)
    # Earlier latexmk passes can contain transient warnings; only the final
    # engine log determines unresolved warnings when that log exists.
    if not log_path.is_file():
        known_warnings = {(item.get("code"), item.get("file"), item.get("line"), item.get("message")) for item in warnings}
        for item in stdout_warnings:
            key = (item.get("code"), item.get("file"), item.get("line"), item.get("message"))
            if key not in known_warnings:
                warnings.append(item)
                known_warnings.add(key)
    if timed_out and not any(item["code"] == "build_timeout" for item in errors):
        errors.insert(0, {"code": "build_timeout", "category": "environment", "file": session["main"], "line": None, "message": f"Build exceeded its wall-clock timeout; process group terminated"})
    if returncode != 0 and not errors:
        errors.append({"code": "latexmk_failure", "category": "build_driver", "file": session["main"], "line": None, "message": build_output.strip().splitlines()[-1] if build_output.strip() else f"latexmk exited {returncode}"})
    for position, item in enumerate(errors):
        item.pop("cascade_of", None)
        item["role"] = "root_candidate" if position == 0 or item["code"] not in {"emergency_stop", "no_output_pdf", "latexmk_failure"} else "cascade"
        if item["role"] == "cascade":
            item["cascade_of"] = 0
    expected_pdf = build_dir / (main.stem + ".pdf")
    produced_pdf = expected_pdf if expected_pdf.is_file() else None
    success = returncode == 0 and produced_pdf is not None and not errors
    if returncode == 0 and produced_pdf is None:
        errors.append({"code": "expected_pdf_missing", "category": "build_driver", "file": session["main"], "line": None, "message": f"Expected PDF was not produced: {expected_pdf.name}", "role": "root_candidate"})
        success = False
    report["errors"] = errors
    report["warnings"] = warnings
    report["log_file"] = str(log_path) if log_path.is_file() else None
    for suffix, field in ((".log", "engine_log"), (".fls", "recorder_file"), (".blg", "bibliography_log")):
        source = build_dir / (main.stem + suffix)
        if source.is_file():
            delivered_log = history / f"{build_id}{'.engine.log' if suffix == '.log' else suffix}"
            shutil.copy2(source, delivered_log)
            report[field] = relative(delivered_log, output)
    rule_runs = [{"rule": rule, "tool": rule.split(None, 1)[0], "run": int(number)} for number, rule in re.findall(r"Run number (\d+) of rule '([^']+)'", build_output)]
    report["rule_runs"] = rule_runs
    passes: dict[str, int] = {}
    for item in rule_runs:
        passes[item["tool"]] = max(passes.get(item["tool"], 0), item["run"])
    report["passes_by_rule"] = passes
    report["pdf_current"] = success
    if success:
        report["status"] = "passed_with_warnings" if warnings else "passed"
        destination = output / "manuscript" / Path(session["main"]).with_suffix(".pdf")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(produced_pdf, destination)
        report["pdf"] = relative(destination, output)
        report["pdf_sha256"] = sha256(destination)
        report["render_check"] = make_preview(destination, output, work)
    else:
        report["status"] = "blocked" if timed_out else "failed"
        destination = output / "manuscript" / Path(session["main"]).with_suffix(".pdf")
        if destination.is_file():
            destination.unlink()
        if preview.is_file():
            preview.unlink()
        report["pdf"] = None
    # Capture recorder/dependency evidence after failed and timed-out builds too.
    write_environment(output, session, command, build_dir, build_id, env)
    dump_json(output / "build_report.json", report)
    dump_json(history / f"{build_id}.json", report)
    publish(work, output, session)
    update_result(work, output, session)
    summary = {"build_id": build_id, "status": report["status"], "returncode": returncode, "duration_seconds": report["duration_seconds"], "pdf": report.get("pdf"), "errors": errors[:8], "warning_count": len(warnings), "report": str(output / "build_report.json"), "log": str(output / "build.log")}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if success else 2


def cross_reference_audit(project: Path, main: str | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    blockers = []
    warnings = []
    labels: dict[str, list[str]] = {}
    refs: list[tuple[str, str, int]] = []
    citations: list[tuple[str, str, int]] = []
    bibkeys: dict[str, list[str]] = {}
    nocite_all = False
    has_external_labels = False
    selected = reachable_sources(project, main)
    bibliography_paths: set[Path] = set()
    has_bibliography_command = False
    for path in selected:
        name = relative(path, project)
        clean_text = strip_comments(read_text(path))
        for match in re.finditer(r"\\(?:bibliography|addbibresource)\s*(?:\[[^]]*\])?\s*\{([^}]+)\}", clean_text):
            has_bibliography_command = True
            for raw in match.group(1).split(","):
                exists, resolved = resolve_reference(project, path, raw.strip(), "bibliography", [])
                if exists and resolved:
                    candidate = Path(resolved)
                    bibliography_paths.add(candidate if candidate.is_absolute() else project / candidate)
        for number, line in enumerate(clean_text.splitlines(), start=1):
            for match in re.finditer(r"\\label\s*\{([^}]+)\}", line):
                labels.setdefault(match.group(1), []).append(f"{name}:{number}")
            for match in re.finditer(r"\\(?:ref|eqref|pageref|autoref|cref|Cref|vref|Vref|fref|Fref)\s*\{([^}]+)\}", line):
                for key in match.group(1).split(","):
                    refs.append((key.strip(), name, number))
            for match in re.finditer(r"\\[A-Za-z]*cite[A-Za-z]*\*?\s*(?:\[[^]]*\]\s*){0,2}\{([^}]*)\}", line, re.I):
                for key in match.group(1).split(","):
                    key = key.strip()
                    if key == "*":
                        nocite_all = True
                    elif key:
                        citations.append((key, name, number))
            for match in re.finditer(r"\\bibitem\s*(?:\[[^]]*\])?\s*\{([^}]+)\}", line):
                bibkeys.setdefault(match.group(1), []).append(f"{name}:{number}")
            if "\\externaldocument" in line:
                has_external_labels = True
    if main and has_bibliography_command:
        supplied_bbl = safe_path(project, main).with_suffix(".bbl")
        if supplied_bbl.is_file():
            bibliography_paths.add(supplied_bbl)
    for path in sorted(bibliography_paths):
        if not path.is_file():
            continue
        name = relative(path, project)
        text = strip_comments(read_text(path))
        for match in re.finditer(r"@\w+\s*[{(]\s*([^,\s]+)", text, re.M):
            number = text.count("\n", 0, match.start()) + 1
            bibkeys.setdefault(match.group(1), []).append(f"{name}:{number}")
        for match in re.finditer(r"\\bibitem\s*(?:\[[^]]*\])?\s*\{([^}]+)\}", text):
            number = text.count("\n", 0, match.start()) + 1
            bibkeys.setdefault(match.group(1), []).append(f"{name}:{number}")
    for key, locations in labels.items():
        if len(locations) > 1:
            blockers.append({"code": "duplicate_label", "message": f"Label {key!r} is defined more than once", "locations": locations})
    for key, locations in bibkeys.items():
        bib_locations = [item for item in locations if item.rsplit(":", 1)[0].endswith(".bib")]
        if len(bib_locations) > 1 or len(set(locations)) > 1 and not bib_locations:
            blockers.append({"code": "duplicate_bibkey", "message": f"Bibliography key {key!r} is defined more than once", "locations": locations})
    for key, name, number in refs:
        if key and key not in labels:
            issue = {"code": "undefined_reference_static", "file": name, "line": number, "message": f"No static \\label{{{key}}} found"}
            (warnings if has_external_labels else blockers).append(issue)
    if not nocite_all:
        for key, name, number in citations:
            if key not in bibkeys:
                blockers.append({"code": "undefined_citation_static", "file": name, "line": number, "message": f"No bibliography entry {key!r} found"})
    return blockers, warnings


def placeholder_audit(project: Path, main: str | None) -> list[dict[str, Any]]:
    findings = []
    pattern = re.compile(r"\b(?:TODO|TBD|FIXME|XXX)\b|\?\?|\\textbf\s*\{\s*\?\?\s*\}", re.I)
    for path in reachable_sources(project, main):
        for number, line in source_lines(path):
            if pattern.search(line):
                findings.append({"code": "placeholder", "file": relative(path, project), "line": number, "message": line.strip()[:300]})
    return findings


def perform_audit(work: Path, output: Path, session: dict[str, Any]) -> dict[str, Any]:
    project = Path(session["project"])
    main_name = session.get("main")
    static_blockers, warnings = cross_reference_audit(project, main_name)
    static_blockers.extend(dependency_inventory(project, main_name))
    placeholders = placeholder_audit(project, main_name)
    blockers = []
    report = load_json(output / "build_report.json", {})
    current_fingerprint = tree_fingerprint(project)
    build_ok = report.get("status") in {"passed", "passed_with_warnings"}
    configuration_matches = bool(report) and report.get("main") == main_name and report.get("engine") == session.get("engine")
    source_matches = bool(report) and report.get("source_tree_sha256") == current_fingerprint
    expected_pdf = output / "manuscript" / Path(main_name).with_suffix(".pdf") if main_name else None
    pdf_matches = bool(expected_pdf and expected_pdf.is_file() and report.get("pdf_sha256") == sha256(expected_pdf))
    verified_build = build_ok and configuration_matches and source_matches and pdf_matches
    # Static parsers are deliberately subordinate to a verified final TeX log
    # for constructs they cannot fully interpret. Duplicate labels/placeholders remain visible.
    for issue in static_blockers:
        if verified_build and issue.get("code") in {"undefined_reference_static", "undefined_citation_static", "missing_input", "missing_bibliography", "missing_graphics", "missing_package", "missing_class"}:
            warnings.append({**issue, "severity_note": "Static-only finding; verified compiler did not report a corresponding failure"})
        else:
            blockers.append(issue)
    blockers.extend(placeholders)
    if not report:
        blockers.append({"code": "build_not_run", "message": "No build report exists"})
    else:
        if not build_ok:
            blockers.append({"code": "build_not_successful", "message": f"Build status is {report.get('status')}"})
        if not source_matches:
            blockers.append({"code": "stale_build", "message": "Sources changed after the last build; run build again"})
        if not configuration_matches:
            blockers.append({"code": "build_configuration_mismatch", "message": "Main file or engine changed after the last build"})
        if build_ok and not pdf_matches:
            blockers.append({"code": "pdf_missing_or_hash_mismatch", "message": "Expected PDF is absent or differs from the build report"})
        blockers.extend(report.get("errors", []))
        for warning in report.get("warnings", []):
            if warning.get("code") in {"undefined_citation", "undefined_reference", "rerun"}:
                blockers.append(warning)
            else:
                warnings.append(warning)
        if build_ok and report.get("render_check", {}).get("preview") != "preview.png":
            blockers.append({"code": "preview_missing", "message": "The current build has no generated first-page preview"})
        elif build_ok and not (output / "preview.png").is_file():
            blockers.append({"code": "preview_missing", "message": "preview.png is absent"})
    main = main_path(session)
    if main is None or not main.is_file():
        blockers.append({"code": "main_not_found", "message": "No configured main .tex file"})
    if not session.get("task_file_found", True):
        blockers.append({"code": "task_missing", "message": "/input/task.md was not found"})
    if len(session.get("requested_engines", [])) > 1 and not session.get("engine_explicit"):
        blockers.append({"code": "engine_ambiguous", "message": "Conflicting requested engines; use configure --engine explicitly"})
    if len(session.get("requested_main_variants", [])) > 1 and not session.get("main_explicit"):
        blockers.append({"code": "main_ambiguous", "message": "Conflicting explicit main-file hints; use configure --main explicitly"})
    unresolved_main_hints = [item["hint"] for item in session.get("requested_main_hints", []) if not item.get("resolved")]
    if unresolved_main_hints and not session.get("main_explicit"):
        blockers.append({"code": "main_hint_unresolved", "message": "Explicit main-file hints did not resolve: " + ", ".join(unresolved_main_hints)})
    case = load_json(Path(session["input"]) / "case.json", {})
    existing = load_json(output / "result.json", {})
    details_path = work / "result-details.json"
    try:
        details = json.loads(read_text(details_path))
        if not isinstance(details, dict):
            raise ValueError("result-details.json must contain an object")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        details = {}
        blockers.append({"code": "invalid_result_details", "message": f"Cannot read result-details.json: {exc}"})
    requested_status = details.get("status", "")
    if not isinstance(requested_status, str) or requested_status not in {"", "complete", "partial", "failed", "failure"}:
        blockers.append({"code": "invalid_requested_status", "field": "status", "message": "status must be complete, partial, or failed (failure is accepted as an alias)"})
    merged = dict(existing) if isinstance(existing, dict) else {}
    for key, value in details.items():
        if key not in PROTECTED_RESULT_KEYS:
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                deep_merge(merged[key], value)
            else:
                merged[key] = value
    if requested_status == "failure":
        merged["status"] = "failed"  # Validate the canonical delivered status.
    uncertainty_items = details.get("uncertainties", [])
    if isinstance(uncertainty_items, list):
        for item in uncertainty_items:
            if isinstance(item, dict) and item.get("blocking") is True:
                blockers.append({"code": "blocking_uncertainty", "message": item.get("item", "Unresolved blocking uncertainty")})
    review = details.get("review", {})
    for field in ("task_requirements_checked", "source_fidelity_checked", "rendered_output_checked"):
        if not isinstance(review, dict) or review.get(field) is not True:
            blockers.append({"code": "review_required", "field": f"review.{field}", "message": "Explicit agent review is required before completion"})
    evidence = details.get("evidence", [])
    if isinstance(review, dict) and not evidence and not str(review.get("evidence_empty_reason", "")).strip():
        blockers.append({"code": "evidence_justification_required", "message": "Provide evidence entries or review.evidence_empty_reason"})
    if isinstance(evidence, list):
        for index, item in enumerate(evidence):
            if not isinstance(item, dict) or any(not item.get(field) for field in ("claim", "source_file", "locator", "target")):
                blockers.append({"code": "evidence_incomplete", "field": f"evidence[{index}]", "message": "Evidence requires claim, source_file, locator, and target"})
    else:
        blockers.append({"code": "evidence_incomplete", "message": "evidence must be an array"})
    ensure_contract(merged, case if isinstance(case, dict) else {})
    missing_fields = []
    for name in required_contract_fields(case if isinstance(case, dict) else {}):
        if merged.get(name) is None or merged.get(name) == "":
            missing_fields.append(name)
            blockers.append({"code": "missing_contract_field", "field": name, "message": f"Required output field {name!r} is null or empty"})
    schema = contract_validation_schema(case if isinstance(case, dict) else {})
    if schema:
        contract_view = json.loads(json.dumps(merged))
        apply_contract_constraints(contract_view, case if isinstance(case, dict) else {})
        blockers.extend(validate_contract_value(contract_view, schema))
    if session.get("case_id") is None:
        blockers.append({"code": "missing_case_id", "message": "case_id was not found in case.json"})
    unique_blockers = list({json.dumps(item, sort_keys=True, ensure_ascii=False): item for item in blockers}.values())
    unique_warnings = list({json.dumps(item, sort_keys=True, ensure_ascii=False): item for item in warnings}.values())
    audit = {"generated_at": utc_now(), "tool_version": VERSION, "ready": not unique_blockers, "blockers": unique_blockers, "warnings": unique_warnings, "missing_contract_fields": missing_fields, "source_tree_sha256": current_fingerprint, "verified_build": verified_build, "scope_note": "Structural checks and explicit review flags do not prove scientific correctness; the agent must inspect the actual evidence and rendered output."}
    dump_json(output / "audit.json", audit)
    return audit


def command_audit(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    session = load_session(work)
    publish(work, output, session)
    audit = perform_audit(work, output, session)
    update_result(work, output, session)
    print(json.dumps({"ready": audit["ready"], "blocker_count": len(audit["blockers"]), "warning_count": len(audit["warnings"]), "blockers": audit["blockers"][:12], "audit": str(output / "audit.json")}, ensure_ascii=False, indent=2))
    return 0 if audit["ready"] else 2


def command_finalize(args: argparse.Namespace) -> int:
    work = Path(args.work).resolve()
    output = Path(args.output).resolve()
    session = load_session(work)
    publish(work, output, session)
    audit = perform_audit(work, output, session)
    result = update_result(work, output, session, final=True, audit=audit)
    # Refresh artifact hashes after the final result-independent files have settled.
    result["artifacts"] = artifact_entries(output)
    result["target_artifacts"] = result["artifacts"]
    case = load_json(Path(session["input"]) / "case.json", {})
    apply_contract_constraints(result, case if isinstance(case, dict) else {})
    dump_json(output / "result.json", result)
    print(json.dumps({"status": result["status"], "ready": audit["ready"], "case_id": result.get("case_id"), "main_tex": result.get("main_result", {}).get("main_tex"), "pdf": result.get("main_result", {}).get("pdf"), "blockers": audit["blockers"][:10], "warnings": audit["warnings"][:10], "result": str(output / "result.json")}, ensure_ascii=False, indent=2))
    return 0 if audit["ready"] and result["status"] not in {"partial", "failed", "failure"} else 2


def command_status(args: argparse.Namespace) -> int:
    output = Path(args.output).resolve()
    result = load_json(output / "result.json", {})
    audit = load_json(output / "audit.json", {})
    main_result = result.get("main_result") if isinstance(result.get("main_result"), dict) else {}
    print(json.dumps({"case_id": result.get("case_id"), "status": result.get("status"), "compile_status": result.get("compile_status"), "main_tex": main_result.get("main_tex"), "pdf": main_result.get("pdf"), "ready": audit.get("ready"), "blocker_count": len(audit.get("blockers", [])), "warning_count": len(audit.get("warnings", []))}, ensure_ascii=False, indent=2))
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--version", action="version", version=VERSION)
    sub = root.add_subparsers(dest="command", required=True)
    def common(item: argparse.ArgumentParser) -> None:
        item.add_argument("--work", default="/app/work")
        item.add_argument("--output", default="/app/output")
    init = sub.add_parser("init", help="Copy inputs, discover project, and save an honest partial result")
    init.add_argument("--input", default="/input")
    common(init)
    init.add_argument("--main", help="Main TeX path relative to the input root")
    init.add_argument("--engine", choices=["auto", "pdflatex", "xelatex", "lualatex"], default="auto")
    init.add_argument("--budget-seconds", type=int, default=800, help="Global helper deadline from initialization; reserves time within the 900-second case budget")
    init.set_defaults(func=command_init)
    configure = sub.add_parser("configure", help="Select or revise main document and engine")
    common(configure)
    configure.add_argument("--main")
    configure.add_argument("--engine", choices=["auto", "pdflatex", "xelatex", "lualatex"], default="auto")
    configure.set_defaults(func=command_configure)
    build = sub.add_parser("build", help="Compile with latexmk and localize independent errors")
    common(build)
    build.add_argument("--engine", choices=["auto", "pdflatex", "xelatex", "lualatex"], default="auto")
    build.add_argument("--timeout", type=int, default=180)
    build.add_argument("--force", action="store_true", help="Force recompilation even when latexmk considers outputs current")
    build.set_defaults(func=command_build)
    audit = sub.add_parser("audit", help="Audit dependencies, references, placeholders, build freshness, and contract fields")
    common(audit)
    audit.set_defaults(func=command_audit)
    finalize = sub.add_parser("finalize", help="Publish all editable artifacts and write the final structured result")
    common(finalize)
    finalize.set_defaults(func=command_finalize)
    status = sub.add_parser("status", help="Print a compact delivery summary")
    common(status)
    status.set_defaults(func=command_status)
    return root


def main() -> int:
    args = parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
