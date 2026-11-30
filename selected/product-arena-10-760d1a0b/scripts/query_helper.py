#!/usr/bin/env python3
"""Validate and replay an Agent-written two-source graph query draft.

Only graph.json and a queries.json array are read. Results and a diagnostic
report are written separately under --work; the input files and result.json are
never modified. Standard library only.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

RESULTS_NAME = "query-helper-results.json"
REPORT_NAME = "query-helper-report.json"
RESULT_FIELDS = (
    "matched_entity_ids", "matched_relation_ids", "result_counts",
    "result_subgraph",
)


def problem(errors, code, message, query_id=None):
    item = {"code": code, "message": message}
    if query_id is not None:
        item["query_id"] = query_id
    errors.append(item)


def atomic_json(path, value):
    """Keep the last complete helper checkpoint if a write is interrupted."""
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp." + str(os.getpid()))
    try:
        temporary.write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def load_json(path):
    raw = Path(path).read_bytes()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


def text(value):
    return isinstance(value, str) and bool(value.strip())


def string_list(value):
    return (isinstance(value, list) and
            all(text(item) for item in value) and
            len(set(value)) == len(value))


def check_evidence(items, owner, declared_sources, errors):
    if not isinstance(items, list) or not items:
        problem(errors, "evidence_missing", owner + ": evidence must be a non-empty array")
        return set()
    found = set()
    for index, item in enumerate(items):
        where = "%s evidence[%d]" % (owner, index)
        if not isinstance(item, dict):
            problem(errors, "evidence_type", where + ": must be an object")
            continue
        source_id = item.get("source_id")
        if not text(source_id) or source_id not in declared_sources:
            problem(errors, "evidence_source", where + ": source_id is not declared in graph.sources")
        else:
            found.add(source_id)
        for field in ("paragraph_id", "quote", "evidence_type"):
            if not text(item.get(field)):
                problem(errors, "evidence_field", where + ": " + field + " must be a non-empty string")
    return found


def validate_graph(graph):
    errors = []
    if not isinstance(graph, dict):
        problem(errors, "graph_type", "graph.json must contain an object")
        return errors, {}, set()
    sources = graph.get("sources")
    if not isinstance(sources, list) or len(sources) < 2:
        problem(errors, "source_count", "graph.sources must contain at least two source objects")
        sources = sources if isinstance(sources, list) else []
    source_ids = []
    for index, source in enumerate(sources):
        if not isinstance(source, dict) or not text(source.get("source_id")):
            problem(errors, "source_structure", "sources[%d].source_id must be a non-empty string" % index)
        else:
            source_ids.append(source["source_id"])
    declared = set(source_ids)
    if len(declared) != len(source_ids) or len(declared) < 2:
        problem(errors, "source_identity", "two or more distinct source_id values are required")
    entities = graph.get("entities")
    relations = graph.get("relations")
    if not isinstance(entities, list):
        problem(errors, "entities_type", "graph.entities must be an array")
        entities = []
    if not isinstance(relations, list):
        problem(errors, "relations_type", "graph.relations must be an array")
        relations = []
    if "alignment_decisions" in graph and not isinstance(graph["alignment_decisions"], list):
        problem(errors, "alignment_type", "graph.alignment_decisions must be an array when present")

    entity_map = {}
    evidence_sources = set()
    required_entity = ("label", "entity_type", "scope", "source_ids", "aliases", "evidence")
    for index, entity in enumerate(entities):
        where = "entities[%d]" % index
        if not isinstance(entity, dict):
            problem(errors, "entity_structure", where + ": must be an object")
            continue
        entity_id = entity.get("entity_id")
        if not text(entity_id):
            problem(errors, "entity_id", where + ": entity_id must be a non-empty string")
            entity_id = None
        elif entity_id in entity_map:
            problem(errors, "entity_id_duplicate", entity_id + ": duplicate entity_id")
        else:
            entity_map[entity_id] = entity
        owner = entity_id or where
        for field in required_entity[:-1]:
            if field not in entity:
                problem(errors, "entity_field", owner + ": missing " + field)
        for field in ("label", "entity_type"):
            if field in entity and not text(entity[field]):
                problem(errors, "entity_field", owner + ": " + field + " must be a non-empty string")
        if entity.get("scope") not in ("concept", "instance"):
            problem(errors, "entity_scope", owner + ": scope must be concept or instance")
        if entity.get("scope") == "instance" and not text(entity.get("instance_identity")):
            problem(errors, "instance_identity", owner + ": instance requires instance_identity")
        source_ids_value = entity.get("source_ids")
        if not string_list(source_ids_value) or not source_ids_value:
            problem(errors, "entity_sources", owner + ": source_ids must be a non-empty unique string array")
            source_ids_value = []
        elif not set(source_ids_value).issubset(declared):
            problem(errors, "entity_sources", owner + ": source_ids contains an undeclared source")
        if not isinstance(entity.get("aliases"), list) or not all(text(a) for a in entity.get("aliases", [])):
            problem(errors, "entity_aliases", owner + ": aliases must be a string array")
        found = check_evidence(entity.get("evidence"), owner, declared, errors)
        evidence_sources.update(found)
        if not found.issubset(set(source_ids_value)):
            problem(errors, "entity_evidence_binding", owner + ": evidence source is absent from source_ids")

    relation_ids = set()
    required_relation = (
        "subject_id", "predicate", "object_id", "source_id", "conditions",
        "condition_entity_ids", "polarity", "claim_origin", "evidence",
    )
    for index, relation in enumerate(relations):
        where = "relations[%d]" % index
        if not isinstance(relation, dict):
            problem(errors, "relation_structure", where + ": must be an object")
            continue
        relation_id = relation.get("relation_id")
        if not text(relation_id):
            problem(errors, "relation_id", where + ": relation_id must be a non-empty string")
            relation_id = None
        elif relation_id in relation_ids:
            problem(errors, "relation_id_duplicate", relation_id + ": duplicate relation_id")
        else:
            relation_ids.add(relation_id)
        owner = relation_id or where
        for field in required_relation:
            if field not in relation:
                problem(errors, "relation_field", owner + ": missing " + field)
        for field in ("subject_id", "object_id"):
            endpoint = relation.get(field)
            if not text(endpoint) or endpoint not in entity_map:
                problem(errors, "relation_endpoint", owner + ": " + field + " does not name a declared entity")
        if not text(relation.get("predicate")):
            problem(errors, "relation_predicate", owner + ": predicate must be a non-empty string")
        source_id = relation.get("source_id")
        if not text(source_id) or source_id not in declared:
            problem(errors, "relation_source", owner + ": source_id is not declared")
        if not isinstance(relation.get("conditions"), list):
            problem(errors, "relation_conditions", owner + ": conditions must be an array")
        condition_ids = relation.get("condition_entity_ids")
        if not string_list(condition_ids):
            problem(errors, "relation_conditions", owner + ": condition_entity_ids must be a unique string array")
            condition_ids = []
        for condition_id in condition_ids:
            if condition_id not in entity_map:
                problem(errors, "condition_endpoint", owner + ": unknown condition entity " + condition_id)
        for field in ("polarity", "claim_origin"):
            if not text(relation.get(field)):
                problem(errors, "relation_field", owner + ": " + field + " must be a non-empty string")
        found = check_evidence(relation.get("evidence"), owner, declared, errors)
        evidence_sources.update(found)
        if not text(source_id) or found != {source_id}:
            problem(errors, "relation_evidence_binding", owner + ": every evidence item must use the relation source_id")
    missing = declared - evidence_sources
    if missing:
        problem(errors, "dual_source_evidence", "no entity/relation evidence for source(s): " + ", ".join(sorted(missing)))
    return errors, entity_map, declared


def predicate_filter(parameters, errors, query_id):
    value = parameters.get("predicate")
    if value is None:
        return None
    if text(value):
        return {value}
    if string_list(value) and value:
        return set(value)
    problem(errors, "query_predicate", "predicate must be a string or non-empty unique string array", query_id)
    return set()


def validate_query(spec, entity_map, declared_sources):
    errors = []
    if not isinstance(spec, dict):
        problem(errors, "query_structure", "query must be an object")
        return errors
    query_id = spec.get("query_id")
    if not text(query_id):
        problem(errors, "query_id", "query_id must be a non-empty string")
        query_id = None
    op = spec.get("op")
    if op not in ("neighbors", "relations", "path"):
        problem(errors, "query_op", "op must be neighbors, relations, or path", query_id)
    direction = spec.get("direction")
    if direction not in ("outgoing", "incoming", "both"):
        problem(errors, "query_direction", "direction must be outgoing, incoming, or both", query_id)
    parameters = spec.get("parameters")
    if not isinstance(parameters, dict):
        problem(errors, "query_parameters", "parameters must be an object", query_id)
        return errors
    path = op == "path"
    allowed = {"start_entity_id", "end_entity_id", "max_depth"} if path else {"entity_id"}
    allowed.update(("predicate", "source_id"))
    unknown = set(parameters) - allowed
    if unknown:
        problem(errors, "query_parameter_ignored", "unsupported parameter(s): " + ", ".join(sorted(unknown)), query_id)
    id_fields = ("start_entity_id", "end_entity_id") if path else ("entity_id",)
    for field in id_fields:
        entity_id = parameters.get(field)
        if not text(entity_id) or entity_id not in entity_map:
            problem(errors, "query_entity", field + " must name an entity in the reloaded graph", query_id)
    source_id = parameters.get("source_id")
    if source_id is not None and (not text(source_id) or source_id not in declared_sources):
        problem(errors, "query_source", "source_id filter is not declared in graph.sources", query_id)
    predicate_filter(parameters, errors, query_id)
    if path:
        depth = parameters.get("max_depth")
        if isinstance(depth, bool) or not isinstance(depth, int) or not 0 <= depth <= 4:
            problem(errors, "query_depth", "path max_depth must be an integer from 0 through 4", query_id)
    if "status" in spec and not text(spec["status"]):
        problem(errors, "query_status", "status must be a string when present", query_id)
    return errors


def selected_relations(graph, spec):
    parameters = spec["parameters"]
    direction = spec["direction"]
    entity_id = parameters["entity_id"]
    predicates = predicate_filter(parameters, [], spec["query_id"])
    source_id = parameters.get("source_id")
    matched = []
    for relation in graph["relations"]:
        if direction == "outgoing" and relation["subject_id"] != entity_id:
            continue
        if direction == "incoming" and relation["object_id"] != entity_id:
            continue
        if direction == "both" and entity_id not in (relation["subject_id"], relation["object_id"]):
            continue
        if predicates is not None and relation["predicate"] not in predicates:
            continue
        if source_id is not None and relation["source_id"] != source_id:
            continue
        matched.append(relation)
    return matched


def query_record(spec, graph_file, entities, relations, path=None):
    entity_ids = sorted({entity["entity_id"] for entity in entities})
    relation_ids = [relation["relation_id"] for relation in relations]
    record = {
        "query_id": spec["query_id"],
        "op": spec["op"],
        "parameters": spec["parameters"],
        "direction": spec["direction"],
        "graph_file": str(graph_file),
        "status": "executed",
        "matched_entity_ids": entity_ids,
        "matched_relation_ids": relation_ids,
        "result_counts": {"entities": len(entity_ids), "relations": len(relation_ids)},
        "result_subgraph": {"entities": entities, "relations": relations},
    }
    if path is not None:
        record["path"] = path
    return record


def execute_neighbors(spec, graph, graph_file):
    matched = selected_relations(graph, spec)
    ids = {spec["parameters"]["entity_id"]}
    for relation in matched:
        ids.update((relation["subject_id"], relation["object_id"]))
        ids.update(relation["condition_entity_ids"])
    entity_map = {entity["entity_id"]: entity for entity in graph["entities"]}
    entities = [entity_map[entity_id] for entity_id in sorted(ids)]
    return query_record(spec, graph_file, entities, matched)


def path_step(relation, node, direction):
    if direction in ("outgoing", "both") and relation["subject_id"] == node:
        return relation["object_id"]
    if direction in ("incoming", "both") and relation["object_id"] == node:
        return relation["subject_id"]
    return None


def execute_path(spec, graph, graph_file):
    parameters = spec["parameters"]
    start = parameters["start_entity_id"]
    end = parameters["end_entity_id"]
    depth = parameters["max_depth"]
    predicates = predicate_filter(parameters, [], spec["query_id"])
    source_id = parameters.get("source_id")
    entity_map = {entity["entity_id"]: entity for entity in graph["entities"]}
    queue = [(start, [start], [])]
    visited = {start}
    cursor = 0
    found = None
    if start == end:
        found = queue[0]
    while cursor < len(queue) and found is None:
        node, entity_path, relation_path = queue[cursor]
        cursor += 1
        if len(relation_path) >= depth:
            continue
        for relation in graph["relations"]:
            if predicates is not None and relation["predicate"] not in predicates:
                continue
            if source_id is not None and relation["source_id"] != source_id:
                continue
            next_id = path_step(relation, node, spec["direction"])
            if next_id is None or next_id in visited:
                continue
            new_entities = entity_path + [next_id]
            new_relations = relation_path + [relation]
            if next_id == end:
                found = (next_id, new_entities, new_relations)
                break
            visited.add(next_id)
            queue.append((next_id, new_entities, new_relations))
    if found is None:
        return query_record(spec, graph_file, [], [], {"entity_ids": [], "relation_ids": []})
    _, entity_path, relation_path = found
    entities = [entity_map[entity_id] for entity_id in sorted(set(entity_path))]
    path = {
        "entity_ids": entity_path,
        "relation_ids": [relation["relation_id"] for relation in relation_path],
    }
    return query_record(spec, graph_file, entities, relation_path, path)


def same_graph_file(value, graph_path, queries_path):
    if not text(value):
        return False
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = queries_path.parent / candidate
    try:
        return candidate.resolve() == graph_path
    except (OSError, ValueError):
        return False


def compare_existing(spec, computed, graph_path, queries_path):
    """Reject stale/tampered claimed results instead of silently overwriting them."""
    errors = []
    query_id = computed["query_id"]
    if spec.get("status") == "executed":
        for field in RESULT_FIELDS + ("graph_file",):
            if field not in spec:
                problem(errors, "executed_result_incomplete", "executed draft lacks " + field, query_id)
    for field in RESULT_FIELDS + ("path",):
        if field in spec and spec[field] != computed.get(field):
            problem(errors, "query_result_mismatch", field + " differs from actual reloaded-graph execution (including evidence objects)", query_id)
    if "graph_file" in spec and not same_graph_file(spec["graph_file"], graph_path, queries_path):
        problem(errors, "query_graph_binding", "graph_file does not resolve to --graph", query_id)
    return errors


def write_report(path, status, graph_path, queries_path, results_path,
                 graph_hash, queries_hash, query_count, results, errors):
    atomic_json(path, {
        "status": status,
        "complete": status == "passed",
        "graph_file": str(graph_path),
        "queries_file": str(queries_path),
        "results_file": str(results_path),
        "graph_sha256": graph_hash,
        "queries_sha256": queries_hash,
        "query_count": query_count,
        "executed_query_count": len(results),
        "executed_query_ids": [item["query_id"] for item in results],
        "errors": errors,
        "scope_limits": [
            "Original-material quote containment and scientific semantics were not checked.",
            "result.json and output_contract were not read or modified.",
            "No PDF/XML parsing, extraction, alignment, rendering, network, or database was used.",
        ],
    })


def run(args):
    graph_path = Path(args.graph).resolve()
    queries_path = Path(args.queries).resolve()
    work = Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    results_path = work / RESULTS_NAME
    report_path = work / REPORT_NAME
    atomic_json(results_path, [])  # invalidate any previous run's partial results
    graph_hash = queries_hash = None
    query_count = 0
    results = []
    errors = []
    try:
        graph, graph_hash = load_json(graph_path)
        specs, queries_hash = load_json(queries_path)
        graph_errors, entity_map, declared_sources = validate_graph(graph)
        errors.extend(graph_errors)
        if not isinstance(specs, list):
            problem(errors, "queries_type", "queries.json must contain an array")
            specs = []
        query_count = len(specs)
        if query_count < 3:
            problem(errors, "query_count", "at least three existing query specifications are required")
        if not graph_errors:
            # Deliberate second disk read: execution never uses an Agent-side in-memory graph.
            execution_graph, execution_hash = load_json(graph_path)
            if execution_hash != graph_hash:
                problem(errors, "graph_changed", "graph.json changed between validation and execution")
            else:
                seen = set()
                covered_sources = set()
                for index, spec in enumerate(specs):
                    query_errors = validate_query(spec, entity_map, declared_sources)
                    query_id = spec.get("query_id") if isinstance(spec, dict) else None
                    if text(query_id) and query_id in seen:
                        problem(query_errors, "query_id_duplicate", query_id + ": duplicate query_id", query_id)
                    if query_errors:
                        errors.extend(query_errors)
                        continue
                    seen.add(query_id)
                    if spec["op"] == "path":
                        computed = execute_path(spec, execution_graph, graph_path)
                    else:
                        computed = execute_neighbors(spec, execution_graph, graph_path)
                    errors.extend(compare_existing(spec, computed, graph_path, queries_path))
                    results.append(computed)
                    atomic_json(results_path, results)  # preserve completed queries after a later failure
                    source_filter = spec["parameters"].get("source_id")
                    if source_filter is not None:
                        covered_sources.add(source_filter)
                    covered_sources.update(
                        relation["source_id"] for relation in computed["result_subgraph"]["relations"]
                    )
                missing_coverage = declared_sources - covered_sources
                if missing_coverage:
                    problem(errors, "query_source_coverage", "queries do not address source(s): " + ", ".join(sorted(missing_coverage)))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        problem(errors, "input_io", type(exc).__name__ + ": " + str(exc))
        status_code = 2
    else:
        status_code = 1 if errors else 0
    status = "passed" if not errors else "failed"
    try:
        write_report(report_path, status, graph_path, queries_path, results_path,
                     graph_hash, queries_hash, query_count, results, errors)
    except OSError as exc:
        print("report_io: " + str(exc), file=sys.stderr)
        return 2
    for item in errors:
        print(item["code"] + ": " + item["message"], file=sys.stderr)
    print("query-helper %s: %d/%d queries executed; results=%s; report=%s" % (
        status, len(results), query_count, results_path, report_path,
    ), file=sys.stderr if errors else sys.stdout)
    return status_code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", required=True, help="Agent-written graph.json (read-only)")
    parser.add_argument("--queries", required=True, help="Agent-written queries.json array (read-only)")
    parser.add_argument("--work", required=True, help="directory for helper results and report")
    args = parser.parse_args()
    try:
        return run(args)
    except OSError as exc:
        print("helper_io: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
